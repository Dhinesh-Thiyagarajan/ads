import io
import json
import os
import tempfile
import unittest
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import psycopg
from fastapi.testclient import TestClient
from PIL import Image
from psycopg import sql
from psycopg.rows import dict_row

# Fixed engine defaults, set before the backend loads .env (which never overrides), so tests don't depend on local settings.
os.environ.update(ALLOW_REGISTRATION="true", DEMO_LOGINS_FILE="", SUPPORT_NAME="", SUPPORT_PHONE="", SUPPORT_EMAIL="", OLLAMA_NUM_GPU="", TEXT_ENGINE="ollama", IMAGE_ENGINE="comfyui", COMFYUI_FAMILY="sdxl",
                  COMFYUI_MODEL="sd_xl_base_1.0.safetensors", OLLAMA_MODEL="qwen3:4b-instruct-2507-q4_K_M")

from backend import core, creative as design, media, social, workers  # noqa: E402
from backend.ai import Copy, GenerationError, Idea, Ollama, Strategy, Writer, next_run, similar_topics
from backend.app import app
from backend.schemas import AIConfig

PROFILE = {"name":"ABC Academy","description":"ABC Academy offers programming and AI courses.",
           "offerings":"Python and applied machine learning","audience":"Students and working professionals",
           "goals":"Increase course enquiries","platforms":["linkedin","instagram","facebook"]}
PASS = "temporary-test-passphrase"


class DatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = "test_" + uuid4().hex
        cls.directory = tempfile.TemporaryDirectory()
        cls.original = core.db
        with cls.original() as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(cls.schema)))

        @contextmanager
        def test_db():
            with psycopg.connect(core.DATABASE_URL,row_factory=dict_row,connect_timeout=5,
                                 options=f"-c timezone=UTC -c search_path={cls.schema}") as conn:
                yield conn

        cls.patches = [
            patch.object(core,"db",test_db),
            patch.object(core,"MEDIA_DIR",Path(cls.directory.name)),
        ]
        for item in cls.patches:
            item.start()
        core.migrate()

    @classmethod
    def tearDownClass(cls):
        for item in reversed(cls.patches):
            item.stop()
        with cls.original() as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(cls.schema)))
        cls.directory.cleanup()

    def setUp(self):
        with core.db() as conn:
            conn.execute("DELETE FROM request_limits")
        self.client = TestClient(app,base_url=core.ORIGIN,headers={"Origin":core.ORIGIN,"X-Postroom":"1"})
        reply = self.client.post("/api/auth/register",json={"name":"Owner","email":f"{uuid4().hex}@example.test","password":PASS})
        self.assertEqual(reply.status_code,201,reply.text)
        self.uid = reply.json()["id"]
        reply = self.client.post("/api/businesses?frequency=off",json=PROFILE)
        self.assertEqual(reply.status_code,201,reply.text)
        self.bid = reply.json()["id"]
        self.path = f"/api/businesses/{self.bid}"

    def account(self):
        with core.db() as conn:
            return conn.execute(
                """INSERT INTO accounts(business_id,platform,external_id,label,token,is_default)
                   VALUES (%s,'linkedin','urn:li:person:demo','Test profile',%s,true) RETURNING id""",
                (self.bid,core.cipher().encrypt(b"test-token").decode())
            ).fetchone()["id"]

    def draft(self,account=None):
        when = core.utcnow()+timedelta(hours=1)
        with core.db() as conn:
            row = conn.execute(
                """INSERT INTO posts(business_id,platform,topic,category,caption,hashtags,account_id,scheduled_at)
                   VALUES (%s,'linkedin','Python practice','Educational','Build a Python practice habit.',
                       ARRAY['#Python'],%s,%s) RETURNING id""",(self.bid,account,when)
            ).fetchone()
        return self.path+"/posts/"+str(row["id"])

    def force_due(self,post_id):
        with core.db() as conn:
            conn.execute("UPDATE publication_jobs SET run_at=now()-interval '1 second' WHERE post_id=%s",(post_id,))

    def test_onboard_and_session_security(self):
        self.assertEqual(self.client.get(self.path).json()["business"]["timezone"],"Asia/Kolkata")
        self.assertEqual(self.client.put(self.path+"/profile",json=PROFILE,headers={"Origin":"https://other.test"}).status_code,403)
        with core.db() as conn:
            password = conn.execute("SELECT password_hash FROM users WHERE id=%s",(self.uid,)).fetchone()["password_hash"]
            self.assertTrue(password.startswith("$argon2id$"))
        self.assertEqual(TestClient(app).get(self.path).status_code,401)
        self.assertEqual(self.client.post("/api/auth/logout").status_code,200)
        self.assertEqual(self.client.get(self.path).status_code,401)

    def test_onboarding_queues_a_batch_and_manual_plan_can_start_it(self):
        outcome = self.client.post("/api/businesses",json=PROFILE)
        self.assertEqual(outcome.status_code,201,outcome.text)
        path = "/api/businesses/"+str(outcome.json()["id"])
        snap = self.client.get(path).json()
        self.assertIsNotNone(snap["ai"]["next_run_at"])
        self.assertEqual(snap["jobs"][0]["source"],"onboarding")
        override = self.client.post(path+"/plan",json={"days":7,"count":3})
        self.assertEqual(override.status_code,202,override.text)
        self.assertEqual(override.json()["id"],snap["jobs"][0]["id"])
        with core.db() as conn:
            conn.execute("UPDATE generation_jobs SET state='cancelled' WHERE id=%s",(override.json()["id"],))

    def test_cross_tenant_posts_and_media(self):
        path = self.draft()
        image = io.BytesIO()
        Image.new("RGB",(32,32)).save(image,format="PNG")
        result = self.client.post(self.path+"/media/creative",files={"file":("image.png",image.getvalue(),"image/png")})
        self.assertEqual(result.status_code,201,result.text)
        other = TestClient(app,base_url=core.ORIGIN,headers={"Origin":core.ORIGIN,"X-Postroom":"1"})
        other.post("/api/auth/register",json={"name":"Other","email":f"{uuid4().hex}@example.test","password":PASS})
        self.assertEqual(other.get(path).status_code,404)
        self.assertEqual(other.get(self.path+"/media/"+str(result.json()["id"])).status_code,404)
        self.assertEqual(self.client.get(self.path+"/media/"+str(result.json()["id"])).status_code,200)
        self.assertEqual(self.client.post(self.path+"/media/creative",files={"file":("not-image.png",b"bad","image/png")}).status_code,422)

    def test_rejection_and_edit_invalidate_approval(self):
        path = self.draft(self.account())
        self.assertEqual(self.client.post(path+"/approve",json={"revision":1}).json()["status"],"scheduled")
        initial = self.client.get(path).json()
        edited = self.client.put(path,json={
            "topic":initial["topic"],"caption":"Revised caption grounded in the business profile.",
            "hashtags":["#Practice"],"media_ids":[],"account_id":initial["account_id"],
            "scheduled_at":initial["scheduled_at"],"revision":1
        })
        self.assertEqual(edited.json()["status"],"awaiting_approval",edited.text)
        self.assertEqual(self.client.post(path+"/approve",json={"revision":1}).status_code,409)
        self.assertEqual(self.client.post(path+"/reject",json={"revision":2}).json()["status"],"rejected")
        self.assertEqual(self.client.post(path+"/approve",json={"revision":2}).status_code,409)
        self.force_due(initial["id"])
        with patch.object(social,"publish") as publish:
            workers.publish_once()
            publish.assert_not_called()
        self.assertEqual(self.client.delete(path+"?revision=2").status_code,200)
        self.assertEqual(self.client.get(path).status_code,404)

    def test_publication_once_and_analytics(self):
        path = self.draft(self.account())
        pid = int(path.rsplit("/",1)[-1])
        self.client.post(path+"/approve",json={"revision":1}).raise_for_status()
        self.force_due(pid)
        with patch.object(social,"publish",return_value=("remote-1",{"id":"remote-1"})) as publish:
            self.assertTrue(workers.publish_once())
            self.assertFalse(workers.publish_once())
            publish.assert_called_once()
        self.assertEqual(self.client.get(path).json()["status"],"published")
        self.assertEqual(self.client.post(path+"/approve",json={"revision":1}).status_code,409)
        with patch.object(social,"insights",return_value={"likes":3}):
            result = self.client.post(self.path+"/analytics/"+str(pid))
            self.assertEqual(result.json(),{"likes":3})
        self.assertEqual(self.client.get(self.path+"/analytics").json()[0]["values"],{"likes":3})

    def test_retry_definite_failure_and_quarantine_ambiguous_attempt(self):
        path = self.draft(self.account())
        pid = int(path.rsplit("/",1)[-1])
        self.client.post(path+"/approve",json={"revision":1}).raise_for_status()
        self.force_due(pid)
        with patch.object(social,"publish",side_effect=social.SocialError("Rate limited",retryable=True)):
            self.assertTrue(workers.publish_once())
        self.assertEqual(self.client.get(path).json()["status"],"scheduled")
        self.force_due(pid)
        with patch.object(social,"publish",side_effect=social.SocialError("Read timed out",uncertain=True)):
            self.assertTrue(workers.publish_once())
        failed = self.client.get(path).json()
        self.assertEqual(failed["status"],"failed")
        self.assertTrue(failed["uncertain"])
        self.assertEqual(self.client.post(path+"/approve",json={"revision":1}).status_code,409)

    def test_interrupted_attempt_is_never_replayed(self):
        path = self.draft(self.account())
        pid = int(path.rsplit("/",1)[-1])
        self.client.post(path+"/approve",json={"revision":1}).raise_for_status()
        with core.db() as conn:
            conn.execute("UPDATE publication_jobs SET state='running',attempt=1 WHERE post_id=%s",(pid,))
            conn.execute("UPDATE posts SET status='publishing' WHERE id=%s",(pid,))
        with patch.object(social,"publish") as publish:
            workers.publish_once()
            publish.assert_not_called()
        self.assertTrue(self.client.get(path).json()["uncertain"])

    def test_dispatcher_checks_snapshot_even_if_status_is_scheduled(self):
        path = self.draft(self.account())
        pid = int(path.rsplit("/",1)[-1])
        self.client.post(path+"/approve",json={"revision":1}).raise_for_status()
        self.force_due(pid)
        with core.db() as conn:
            conn.execute("UPDATE posts SET caption='Unexpected change' WHERE id=%s",(pid,))
        with patch.object(social,"publish") as publish:
            self.assertTrue(workers.publish_once())
            publish.assert_not_called()
        self.assertEqual(self.client.get(path).json()["status"],"awaiting_approval")

    def test_oauth_state_one_use_encrypted_account_selection(self):
        with patch.dict(os.environ,{"LINKEDIN_CLIENT_ID":"app","LINKEDIN_CLIENT_SECRET":"secret"}):
            url = self.client.post(self.path+"/oauth/linkedin").json()["url"]
            state = parse_qs(urlsplit(url).query)["state"][0]
            callback = "/api/oauth/linkedin/callback"
            self.assertEqual(self.client.get(callback+"?state=incorrect&code=code").status_code,400)
            choice = social.AccountChoice("urn:li:person:123","Business profile","test-token","refresh",None,["w_member_social"])
            with patch.object(social,"exchange",return_value=[choice]) as exchange:
                response = self.client.get(callback+f"?state={state}&code=code",follow_redirects=False)
                self.assertEqual(response.status_code,303,response.text)
                exchange.assert_called_once_with("linkedin","code")
                self.assertEqual(self.client.get(callback+f"?state={state}&code=code").status_code,400)
            selected = parse_qs(urlsplit(response.headers["location"]).query)["choice"][0]
            url = self.path+"/oauth/choices/"+selected
            self.assertEqual(self.client.get(url).json(),[{"label":"Business profile","platform":"linkedin","index":0}])
            self.client.post(url,json={"choice":0}).raise_for_status()
            with core.db() as conn:
                account = conn.execute("SELECT token,refresh_token FROM accounts WHERE business_id=%s",(self.bid,)).fetchone()
            self.assertNotEqual(account["token"],"test-token")
            self.assertEqual(core.cipher().decrypt(account["token"].encode()),b"test-token")
            self.assertNotIn("test-token",self.client.get(self.path).text)

    def test_recurring_generation_regeneration_and_notifications(self):
        with core.db() as conn:
            conn.execute("UPDATE ai_configs SET settings=jsonb_set(settings,'{frequency}',to_jsonb('weekly'::text)),next_run_at=now()-interval '1 minute' WHERE business_id=%s",(self.bid,))
        self.assertEqual(workers.schedule_due(),1)
        self.assertEqual(workers.schedule_due(),0)
        strategy = Strategy(objective="Increase enquiries",positioning="Practical education",pillars=["Tips","Tutorials"],
                            ideas=[Idea(topic="Python practice",category="Educational",angle="Build a study habit")])
        copy = Copy(caption="Create a Python study routine and practice small programs.",hashtags=["Python"],
                    headline="Build your Python habit",image_prompt="Editorial photograph of student working at a desk",
                    call_to_action="Explore the courses")
        artwork = Image.new("RGB",(512,384),"#d1bf9e")
        with (patch.object(Writer,"strategy",return_value=strategy),patch.object(Writer,"draft",return_value=copy),
              patch.object(design,"generate_art",return_value=artwork),patch.object(media.ComfyUI,"release")):
            self.assertTrue(workers.run_until_idle())
        snap = self.client.get(self.path).json()
        self.assertEqual(snap["posts"][0]["status"],"awaiting_approval")
        self.assertEqual(snap["posts"][0]["hashtags"],["#Python"])
        self.assertEqual(snap["jobs"][0]["source"],"recurring")
        self.assertEqual(snap["notifications"][0]["kind"],"drafts_ready")
        item = snap["posts"][0]
        picture = self.client.get(self.path+"/media/"+str(item["media_ids"][0]))
        self.assertEqual(Image.open(io.BytesIO(picture.content)).size,(1200,1200))  # LinkedIn square
        path = self.path+"/posts/"+str(item["id"])
        self.client.post(path+"/approve",json={"revision":1}).raise_for_status()
        self.assertEqual(self.client.post(path+"/regenerate/image",json={"revision":1}).status_code,202)
        with core.db() as conn:
            conn.execute("UPDATE generation_jobs SET state='running' WHERE business_id=%s AND mode='image'",(self.bid,))
        with patch.object(design,"generate_art",return_value=artwork),patch.object(media.ComfyUI,"release"):
            self.assertTrue(workers.run_until_idle())
        item = self.client.get(path).json()
        self.assertEqual(item["revision"],2)
        self.assertEqual(item["status"],"awaiting_approval")
        self.assertEqual(self.client.post(path+"/regenerate/caption",json={"revision":2}).status_code,202)
        with patch.object(Writer,"draft",return_value=copy.model_copy(update={"caption":"A different Python exercise for your next practice session."})):
            self.assertTrue(workers.run_until_idle())
        self.assertIn("different Python exercise",self.client.get(path).json()["caption"])


class AdapterTests(unittest.TestCase):
    def test_ollama_validates_and_retries(self):
        model = Ollama(AIConfig())
        request = httpx.Request("POST","http://localhost/api/chat")
        malformed = httpx.Response(200,request=request,json={"message":{"content":"no JSON"}})
        valid = httpx.Response(200,request=request,json={"message":{"content":json.dumps({
            "caption":"Write a small program every week for practice.","hashtags":["Python"],
            "headline":"Build a Python habit","image_prompt":"A student working in a modern classroom",
            "call_to_action":"Explore classes"
        })}})
        with patch.object(model,"models",return_value=[model.config.model]), patch("backend.ai.httpx.post",side_effect=[malformed,valid]) as generate:
            copy = model.draft(PROFILE,{"topic":"Python"},"instagram")
            self.assertEqual(copy.hashtags,["#Python"])
            self.assertEqual(generate.call_count,2)
            self.assertIn("image_prompt",generate.call_args.kwargs["json"]["format"]["properties"])
            # stays loaded for the rest of the job; the worker unloads it before images
            self.assertEqual(generate.call_args.kwargs["json"]["keep_alive"],"5m")
            self.assertNotIn("num_gpu",generate.call_args.kwargs["json"]["options"])
            self.assertEqual(generate.call_args.kwargs["json"]["options"]["num_predict"],1400)
        with patch.dict(os.environ,{"OLLAMA_NUM_GPU":"24"}):
            self.assertEqual(model.options(0,"task",Copy)["num_gpu"],24)
        with patch("backend.ai.httpx.post") as unload:
            model.release()
        self.assertEqual(unload.call_args.kwargs["json"],{"model":model.config.model,"keep_alive":0})
        with patch.object(model,"models",return_value=[]):
            with self.assertRaisesRegex(GenerationError,"unavailable"):
                model.draft(PROFILE,{"topic":"Python"},"linkedin")
        with patch("backend.ai.httpx.get",side_effect=httpx.ConnectError("offline")):
            with self.assertRaisesRegex(GenerationError,"Ollama is unavailable"):
                model.models()

    def test_comfyui_checkpoint_and_background_render(self):
        image = io.BytesIO()
        Image.new("RGB",(512,384),"#b98a61").save(image,format="PNG")
        config = AIConfig(width=512,height=384,image_mode="comfyui")
        engine = media.ComfyUI(config)
        requests = []
        def handler(request):
            requests.append(request)
            path = request.url.path
            if path=="/prompt": return httpx.Response(200,json={"prompt_id":"job"})
            if path=="/history/job": return httpx.Response(200,json={"job":{"outputs":{"8":{"images":[{"filename":"photo.png","subfolder":"","type":"output"}]}}}})
            if path=="/view": return httpx.Response(200,content=image.getvalue())
            if path=="/upload/image": return httpx.Response(200,json={"name":"reference.jpg"})
            raise AssertionError(path)
        with patch("backend.media.httpx.get",return_value=httpx.Response(200,request=httpx.Request("GET","http://localhost"),json={
            "CheckpointLoaderSimple":{"input":{"required":{"ckpt_name":[[config.image_model]]}}}
        })):
            self.assertIn(config.image_model,engine.checkpoints())
        original = httpx.Client
        with patch("backend.media.httpx.Client",side_effect=lambda **kwargs:original(transport=httpx.MockTransport(handler),**kwargs)):
            background = engine.generate("Classroom",Image.new("RGB",(512,384)))
        self.assertEqual(background.size,(512,384))
        prompt = json.loads(requests[1].content)["prompt"]
        self.assertEqual(prompt["9"]["class_type"],"VAEEncode")
        from backend.schemas import Profile
        self.assertEqual(prompt["5"]["inputs"]["latent_image"],["9",0])
        self.assertAlmostEqual(prompt["5"]["inputs"]["denoise"],1-config.reference_strength)
        self.assertNotIn("9",engine.workflow("Classroom"))
        poster = design.compose(Profile.model_validate(PROFILE).model_dump(),
                                {"headline":"Learn Python","supporting_text":"Practical programming","direction":"technology"},
                                (512,384),background)
        self.assertEqual(poster.size,(512,384))

    def test_creative_direction_respects_subject_and_varies_within_batch(self):
        self.assertEqual(design.choose_direction(PROFILE,"XI Mathematics"),"coaching")
        self.assertEqual(design.choose_direction(PROFILE,"Hospital software alerts"),"photographic")
        self.assertEqual(design.choose_direction(PROFILE,"CRM pipeline management"),"technology")
        self.assertEqual(design.choose_direction(PROFILE,"Python for students"),"technology")
        self.assertEqual(design.choose_direction(PROFILE,"XI Mathematics","coaching",{"coaching":1}),"illustrated")
        prompt = design.art_prompt(PROFILE,{"topic":"CRM contacts","image_prompt":"A laptop on a desk"},"technology")
        self.assertIn("sales and customer management",prompt)
        self.assertIn("A laptop on a desk",prompt)

    def test_poster_requires_artwork(self):
        with self.assertRaisesRegex(media.ImageServiceError,"no subject artwork"):
            design.compose(PROFILE,{"headline":"Learn Python"},(512,384),None)


    def test_publishing_request_shapes(self):
        post = {"caption":"Learn more with us.","hashtags":["#Learn"],"media_ids":[],"platform":"facebook",
                "topic":"Programming","business_id":1}
        account = {"external_id":"123"}
        with patch.object(social,"call",return_value=httpx.Response(200,json={"id":"fb-1"})) as call:
            self.assertEqual(social.publish(post,account,"token")[0],"fb-1")
            self.assertTrue(call.call_args.args[1].endswith("/123/feed"))
            self.assertEqual(call.call_args.kwargs["data"]["message"],"Learn more with us.\n\n#Learn")
        with patch.object(social,"call",return_value=httpx.Response(201,headers={"x-restli-id":"urn:li:share:test"})) as call:
            post["platform"]="linkedin"
            self.assertEqual(social.publish(post,{"external_id":"urn:li:person:123"},"token")[0],"urn:li:share:test")
            self.assertTrue(call.call_args.args[1].endswith("/rest/posts"))
            self.assertTrue(call.call_args.kwargs["linkedin"])
        def fake_graph(method,url,**kwargs):
            if method=="GET": return httpx.Response(200,json={"status_code":"FINISHED"})
            return httpx.Response(200,json={"id":"remote-"+str(len(kwargs["data"]))})
        with patch.object(core,"MEDIA_ORIGIN","https://images.example.test"), patch.object(social,"call",side_effect=fake_graph) as call:
            post.update(platform="instagram",media_ids=[1,2])
            self.assertTrue(social.publish(post,account,"token")[0].startswith("remote-"))
            self.assertEqual(call.call_args_list[-1].args[1].rsplit("/",1)[-1],"media_publish")
            self.assertTrue(call.call_args_list[-1].kwargs["actual_publish"])

    def test_platform_http_errors_are_classified(self):
        def handler(request):
            return httpx.Response(503,json={"error":{"message":"redacted"}})
        original = httpx.Client
        with patch("backend.social.httpx.Client",side_effect=lambda **kwargs:original(transport=httpx.MockTransport(handler),**kwargs)):
            with self.assertRaises(social.SocialError) as context:
                social.call("POST","https://example.test/publish",actual_publish=True)
            self.assertTrue(context.exception.uncertain)
            self.assertFalse(context.exception.retryable)
            with self.assertRaises(social.SocialError) as preflight:
                social.call("POST","https://example.test/upload")
            self.assertTrue(preflight.exception.retryable)

    def test_rephrased_pitch_matches_existing_topic(self):
        self.assertTrue(similar_topics("Why Java Still Matters for Students","Why Java Remains a Foundational Language"))
        self.assertFalse(similar_topics("Build a Java Calculator","Why Java Remains a Foundational Language"))

    def test_next_run_has_local_cadence(self):
        cfg = AIConfig(frequency="custom",custom_days=[2],run_hour=9)
        result = next_run(cfg,"Asia/Kolkata")
        self.assertEqual((result.weekday(),result.hour,result.minute),(2,3,30))
        self.assertIsNone(next_run(cfg.model_copy(update={"frequency":"off"}),"Asia/Kolkata"))


if __name__=="__main__":
    unittest.main()
