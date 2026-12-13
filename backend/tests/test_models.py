"""Open-model connections: OpenAI-compatible model server and ComfyUI image families. No network."""
import json
import os
import unittest
from unittest.mock import patch

import httpx

from backend import media
from backend.ai import Copy, GenerationError, ModelServer, engine, Ollama
from backend.schemas import AIConfig

COPY = {"caption": "Try the balance method tonight with your child.", "hashtags": ["#Maths", "#Algebra"],
        "headline": "The 5-minute balance trick", "call_to_action": "Message us to join",
        "direction": "illustrated", "image_prompt": "A student balancing an equation on a scale",
        "supporting_text": ""}


def chat(content, status=200):
    request = httpx.Request("POST", "http://127.0.0.1:8000/v1/chat/completions")
    return httpx.Response(status, request=request, json={"choices": [{"message": {"content": content}}]})


class ModelServerTests(unittest.TestCase):
    def setUp(self):
        self.cfg = AIConfig(text_engine="server", server_model="company-a-posts")

    def copy_payload(self):
        valid = dict(COPY)
        fields = Copy.model_fields
        return {key: value for key, value in valid.items() if key in fields}

    def test_engine_selection(self):
        self.assertIsInstance(engine(self.cfg), ModelServer)
        self.assertIsInstance(engine(AIConfig(text_engine="ollama")), Ollama)

    def test_url_accepts_v1_base_and_rejects_unconfigured_remote(self):
        self.assertEqual(ModelServer(AIConfig(server_url="http://127.0.0.1:8000/v1")).url("models"),
                         "http://127.0.0.1:8000/v1/models")
        self.assertEqual(ModelServer(self.cfg).url("models"), "http://127.0.0.1:8000/v1/models")
        with self.assertRaises(ValueError):
            AIConfig(server_url="https://models.example.com")
        with patch.dict(os.environ, {"MODEL_SERVER_BASE_URL": "https://models.example.com/v1"}):
            self.assertEqual(AIConfig(server_url="https://models.example.com/v1").server_url, "https://models.example.com/v1")

    def test_structured_falls_back_and_retries_invalid_json(self):
        rejected = chat("", status=400)
        fenced = chat("```json\n" + json.dumps(self.copy_payload()) + "\n```")
        with patch("backend.ai.httpx.post", side_effect=[rejected, chat("not json"), fenced]) as post, \
             patch.dict(os.environ, {"MODEL_SERVER_API_KEY": "test-key"}):
            result = ModelServer(self.cfg).structured(Copy, "Write a post")
        self.assertEqual(result.headline, COPY["headline"])
        first, second = post.call_args_list[0].kwargs, post.call_args_list[1].kwargs
        self.assertEqual(first["json"]["model"], "company-a-posts")
        self.assertIn("chat_template_kwargs", first["json"])
        self.assertNotIn("chat_template_kwargs", second["json"])
        self.assertEqual(second["json"]["response_format"]["type"], "json_schema")
        self.assertEqual(first["headers"], {"Authorization": "Bearer test-key"})
        self.assertIn("Validate these fields", post.call_args_list[2].kwargs["json"]["messages"][1]["content"])

    def test_auth_errors_stop_immediately(self):
        with patch("backend.ai.httpx.post", return_value=chat("", status=401)) as post:
            with self.assertRaises(GenerationError):
                ModelServer(self.cfg).structured(Copy, "Write a post")
        self.assertEqual(post.call_count, 1)

    def test_models_lists_served_ids(self):
        request = httpx.Request("GET", "http://127.0.0.1:8000/v1/models")
        listing = httpx.Response(200, request=request, json={"data": [{"id": "Qwen/Qwen3.8-27B-FP8"}, {"id": "company-a-posts"}]})
        with patch("backend.ai.httpx.get", return_value=listing):
            self.assertIn("company-a-posts", ModelServer(self.cfg).models())
        with patch("backend.ai.httpx.get", side_effect=httpx.ConnectError("offline")):
            with self.assertRaises(GenerationError):
                ModelServer(self.cfg).models()


class ImageFamilyTests(unittest.TestCase):
    def graph(self, family, **settings):
        cfg = AIConfig(image_mode="comfyui", image_family=family, **settings)
        return media.ComfyUI(cfg).workflow("A student at a desk", dimensions=(896, 704), seed=7)

    def test_qwen_image_workflow(self):
        graph = self.graph("qwen_image", image_model="qwen_image_2512_fp8_e4m3fn.safetensors", steps=20)
        self.assertEqual(graph["10"]["inputs"]["unet_name"], "qwen_image_2512_fp8_e4m3fn.safetensors")
        self.assertEqual(graph["11"]["inputs"], {"clip_name": "qwen_2.5_vl_7b_fp8_scaled.safetensors", "type": "qwen_image"})
        self.assertEqual(graph["12"]["inputs"]["vae_name"], "qwen_image_vae.safetensors")
        self.assertEqual(graph["4"]["class_type"], "EmptySD3LatentImage")
        self.assertEqual((graph["4"]["inputs"]["width"], graph["4"]["inputs"]["height"]), (896, 704))
        self.assertEqual(graph["5"]["inputs"]["model"], ["13", 0])
        self.assertEqual(graph["6"]["inputs"]["vae"], ["12", 0])
        self.assertEqual(graph["5"]["inputs"]["steps"], 20)

    def test_z_image_workflow_and_overrides(self):
        graph = self.graph("z_image", image_model="z_image_turbo_int8_convrot.safetensors", steps=8)
        self.assertEqual(graph["11"]["inputs"], {"clip_name": "qwen_3_4b_fp8_mixed.safetensors", "type": "lumina2"})
        self.assertEqual(graph["3"]["class_type"], "ConditioningZeroOut")  # no guidance, so no negative prompt
        override = self.graph("z_image", image_text_encoder="qwen_3_4b.safetensors")
        self.assertEqual(override["11"]["inputs"]["clip_name"], "qwen_3_4b.safetensors")
        self.assertEqual(graph["12"]["inputs"]["vae_name"], "ae.safetensors")
        self.assertEqual(graph["5"]["inputs"]["cfg"], 1.0)

    def test_sdxl_unchanged_and_model_listing_per_family(self):
        self.assertEqual(self.graph("sdxl")["1"]["class_type"], "CheckpointLoaderSimple")
        request = httpx.Request("GET", "http://127.0.0.1:8188/object_info/UNETLoader")
        listing = httpx.Response(200, request=request, json={"UNETLoader": {"input": {"required": {"unet_name": [["qwen_image_2512_fp8_e4m3fn.safetensors"]]}}}})
        with patch("backend.media.httpx.get", return_value=listing) as get:
            models = media.ComfyUI(AIConfig(image_family="qwen_image")).checkpoints()
        self.assertEqual(models, ["qwen_image_2512_fp8_e4m3fn.safetensors"])
        self.assertTrue(get.call_args.args[0].endswith("/object_info/UNETLoader"))


if __name__ == "__main__":
    unittest.main()
