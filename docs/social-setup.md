# Social account setup

TwoByte Ads uses the official OAuth authorization-code flows. Add the server-only app credentials to `.env` and restart TwoByte Ads. Keep the same `TOKEN_ENCRYPTION_KEY` across restarts. OAuth state is single-use, tied to the current session, and expires after ten minutes. The OAuth callback discards the code and stores the candidate credentials encrypted until the owner chooses an account.

## LinkedIn

1. Create or select a developer app. Enable Sign In with LinkedIn using OpenID Connect and Share on LinkedIn for member posting.
2. Add the exact redirect URI `${APP_ORIGIN}/api/oauth/linkedin/callback` in that app. Use an HTTPS origin if required by the app configuration.
3. Set `LINKEDIN_CLIENT_ID` and `LINKEDIN_CLIENT_SECRET`. The default scopes are `openid profile w_member_social`.
4. For organization posting, request LinkedIn Community Management API access and the appropriate organization admin and publishing scopes. Add `w_organization_social` and the approved scope for organization ACL discovery, normally `rw_organization_admin`, to `LINKEDIN_SCOPES`. The signed-in member must administer the page. Organization reporting requires provider-granted read access.
5. Open Social accounts → Connect LinkedIn. Choose a profile or eligible organization. Programmatic refresh is used only when LinkedIn provides a refresh token. Otherwise reconnect when the token expires.

[OAuth flow](https://learn.microsoft.com/en-us/linkedin/shared/authentication/authorization-code-flow) · [Posts API](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api?view=li-lms-2026-09) · [Images API](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/images-api?view=li-lms-2026-09) · [Programmatic refresh](https://learn.microsoft.com/en-us/linkedin/shared/authentication/programmatic-refresh-tokens)

## Facebook and Instagram

1. Configure a Meta app with Facebook Login and the required Graph products. Set `META_APP_ID` and `META_APP_SECRET`.
2. Register both exact redirects `${APP_ORIGIN}/api/oauth/facebook/callback` and `${APP_ORIGIN}/api/oauth/instagram/callback`. Use HTTPS where Meta requires it. In development mode, only app roles and eligible test accounts can authorize. Production use can require App Review, Advanced Access and business verification.
3. For Facebook Pages, authorize `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, and, for comment replies, `pages_read_user_content` and `pages_manage_engagement`. The Facebook user must have publishing access to the destination Page.
4. For Instagram, link a professional Business or Creator account to a Facebook Page. Grant `pages_show_list`, `pages_read_engagement`, `instagram_basic`, `instagram_content_publish`, and `instagram_manage_comments`. Set `PUBLIC_MEDIA_ORIGIN` to a public HTTPS origin that forwards only `/public/media/*` to this app. Meta must be able to download the signed JPEG URLs from its servers. TwoByte Ads checks media container readiness before publishing a single image or an image carousel.
5. Choose the eligible account in Social accounts. Meta credentials are exchanged for a long-lived user token before Page discovery. The application stores the Page credentials and prompts reauthorization when the provider rejects them.
6. In the app's settings, fill in the URLs Meta requires for review:
   - Privacy policy: `${APP_ORIGIN}/privacy`; terms of service: `${APP_ORIGIN}/terms` (company details come from `LEGAL_NAME`, `LEGAL_ADDRESS`, `SUPPORT_EMAIL`).
   - Deauthorize callback: `${APP_ORIGIN}/api/webhooks/meta/deauthorize`.
   - Data deletion request callback: `${APP_ORIGIN}/api/webhooks/meta/data-deletion`. Both check Meta's signed request with `META_APP_SECRET`, disconnect the Pages and Instagram accounts that Facebook user connected, and delete their tokens. Meta shows the user a confirmation code and a status page.
   - Webhooks (optional): `${APP_ORIGIN}/api/webhooks/meta` with `META_WEBHOOK_VERIFY_TOKEN`.
7. Importing past posts (Social accounts → **Import past posts**) uses the same permissions: `pages_read_engagement` for Facebook and `instagram_basic` for Instagram. Videos and Reels are skipped.
8. **Analytics:** the connection also asks for `read_insights` (Facebook) and `instagram_manage_insights` (Instagram). They are optional: if a user declines them, posting still works and the app falls back to likes and comments. Include them in App Review. Accounts connected before this change weren't asked; the Analytics page names them and asks the client to reconnect.

Public Instagram delivery only exposes media through a time-limited signature. A public OAuth callback origin and HTTPS proxy depend on your platform settings and hosting. No proxy or tunnel was provisioned as part of local setup.

[Meta Instagram collection](https://www.postman.com/meta/instagram/documentation/6yqw8pt/instagram-api?entity=request-23987686-e2cfad80-45dd-4111-9ac4-9ae96b9d7ed0) · [Facebook Page Photos](https://developers.facebook.com/docs/graph-api/reference/page/photos/)

Paid ads and comment automation are covered in [Ads, comments and learning setup](ads-setup.md).

## Reporting and failure handling

- LinkedIn organization statistics are returned where authorized. LinkedIn personal analytics are unavailable in this implementation.
- **Instagram posts:** likes, comments, reach, views, saves, shares, total interactions, plus profile visits and follows (photos and carousels) or average watch time and skip rate (Reels).
- **Facebook posts:** reactions, comments, shares, reach (`post_total_media_view_unique`) and views (`post_media_view`).
- **Missing metrics:** Meta renames and retires metrics often. If it rejects the list, each metric is asked for on its own, and the ones it no longer accepts are left out. Metrics refresh every 6 hours for posts from the last 45 days; click **Refresh** on a published post for an immediate update.
- **Daily account snapshot:** once a day the app saves followers, reach, views and profile visits for every connected Page and Instagram account. For Instagram it also saves follower demographics (age, gender, city, country) and when followers are online. Meta keeps account data for only about 90 days; the snapshots keep the history for reports.
  - Meta returns demographics and online hours only for accounts with 100+ followers. Below that, these parts stay empty and the app uses its own data.
  - Meta's documentation doesn't say which time zone `online_followers` hours are in. The app assumes Pacific time, as Meta has used before. Check this against Instagram's own Insights screen with a real account.
- **How the numbers are used:**
  - *Scoring:* posts are scored against the client's usual post. Saves, shares and follows count more than likes. Where Meta reports reach, the score is half interactions, half reach.
  - *Posting times:* new posts are scheduled at the hours the followers are most often online (between 08:00 and 21:59 local). Without that data, the app uses the hours of the client's best past posts, then the default times.
  - *Writing:* a one-line audience summary (for example "Followers: 62% women; ages 25-34 (41%)...") is given to the AI for new drafts and ad copy.
  - *Ads:* new ads start with the age range holding about 70% of the followers and the countries with at least 10% of them. The owner can change both.
  - *Ad reports:* Meta ads show who they reached by age, gender, placement and region (refreshed every 6 hours).
- A temporary connection failure before submission or explicit rate limit may be retried. Timeouts, ambiguous server errors, or interruptions during a publish attempt require review on the social platform before taking any further action. TwoByte Ads never replays these attempts automatically.
- The browser and integration tests use test data and mocked provider responses. Live account connection, posting, and insights require credentials and the permissions above.
