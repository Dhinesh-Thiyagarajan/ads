# Ads, comments and learning setup

TwoByte Ads can promote approved posts as paid ads, answer comments, and learn from what performs best. This page covers the credentials those features need. Restart the app and its workers after changing `.env`.

Run the growth worker alongside the others: `python -m backend.workers growth`. It reads comments, collects metrics, launches approved ads, tracks spend and runs the weekly learning.

## Sandbox (no accounts needed)

Set `SANDBOX_MODE=true` to try everything without real accounts:

- **Ads → Sandbox Meta Ads / Sandbox Google Ads** connects a simulated ad account. Campaigns run through the same approval, caps and pausing, and spend accrues at about 92% of the daily budget. No money is spent and nothing is sent to Meta or Google.
- **Comments → Try it with a test comment** adds a comment to any post. The AI sorts and answers it, but the reply is never posted anywhere.

Turn the sandbox off in production.

## Spending safety

- Nothing spends money until the **business owner** approves a campaign, and editing an approved campaign cancels the approval.
- Set a **monthly cap** on the Ads page. A campaign is approved only if its total budget fits in what is left of the cap. Live campaigns pause when the month's spend reaches it.
- **Meta:** each ad set uses a lifetime budget with an end time, so Meta itself stops spending at the campaign total.
- **Google:** Search campaigns have a daily budget and an end date. The app also pauses them when they reach their total. Google can spend up to twice the daily budget on a single day.
- **Auto budget (Meta):** the ads share one Meta campaign per month whose lifetime budget is what's left of the cap. Meta can't spend past it (details below).
- Every campaign is created **paused** and is switched on only after all its parts exist. If a launch fails part-way, the parts already created stay paused in your ad account. If the platform doesn't confirm the final step, the campaign is marked for you to check before relaunching.

## Auto budget (Meta ads)

Turn on **Auto budget** under *Spending limits* on the Ads page. Meta ads then have no budget of their own: they share the month's budget, and the money follows reach. Google ads keep their fixed daily budgets.

- **Shared campaign:** each month's boosted posts go into one Meta campaign (objective *Awareness*, optimising for *Reach*). Each post is an ad set inside it.
  - The campaign has a lifetime budget: what has been spent plus what's left of the monthly cap after fixed-budget ads. With a largest daily budget set, it's also limited to that amount × the days left.
  - Meta spreads that budget over the rest of the month, and shifts it in real time toward the ad sets reaching the most people per rupee.
- **Daily check, by the app:** once a day the app compares the ads. An ad is paused if both of these hold:
  - it has had a fair test (default: at least ₹400 spent and 3 days live)
  - it reaches fewer than half as many people per rupee as the best ad

  It never pauses the last live ad. The same check raises or lowers the shared budget when the cap changes or a fixed-budget ad takes part of it, and closes the campaign when the month ends.
- **Suggestions:** each week, the published posts from the last 30 days that reached at least 1.2× your usual post (and were never promoted) become ad drafts. At most two are open at a time. The AI writes the copy, and nothing spends until the owner approves.
- **What's logged:** every change, with its reason, appears under *Auto budget → Recent changes*, and the owner gets a notification.
- **Rules, not the AI, decide money:** all budget changes and pauses come from plain arithmetic rules. The AI only writes ad copy.
- **Settings:** the owner turns auto budget and suggestions on or off. The account manager can change the fair test (`ads_test_spend`, `ads_test_days`) and the pause threshold (`ads_pause_ratio`, default 0.5).

The sandbox simulates this: ads get different reach per rupee, and stronger ads take a larger share of the budget.

## Meta Ads

Meta Ads uses the same Meta app as Facebook and Instagram publishing (`META_APP_ID`, `META_APP_SECRET`).

1. Add the **Marketing API** product to the Meta app. Register the redirect `${APP_ORIGIN}/api/oauth/meta_ads/callback`.
2. The connection requests `ads_management`, `ads_read`, `pages_show_list`, `pages_read_engagement` and `pages_manage_ads`. Outside development mode these need App Review, Advanced Access and business verification.
3. The Facebook user must have advertiser access to the ad account and the Page the ads run as.
4. Open **Ads → Connect Meta Ads** and choose an active ad account.
5. Website-visit ads upload the post's image and link to your website. Post boosts need a post already published on a Facebook Page.

Meta's own [sandbox ad accounts](https://developers.facebook.com/docs/marketing-api/sandbox-mode/) let you test the real API without spending.

## Google Ads

1. In Google Cloud, create an OAuth client (Web application) and enable the Google Ads API. Add the redirect `${APP_ORIGIN}/api/oauth/google_ads/callback`. Set `GOOGLE_ADS_CLIENT_ID` and `GOOGLE_ADS_CLIENT_SECRET`.
2. In a Google Ads **manager account**, apply for a developer token (API Center). Set `GOOGLE_ADS_DEVELOPER_TOKEN`. A new token works only with test accounts until Google approves Basic Access.
3. If you reach client accounts through a manager account, set `GOOGLE_ADS_LOGIN_CUSTOMER_ID` to the manager's ID (digits only).
4. `GOOGLE_ADS_API_VERSION` defaults to `v26`. Google retires old versions about a year after release.
5. Open **Ads → Connect Google Ads**. Manager accounts are skipped; choose a client account.

Campaigns are Search campaigns with responsive search ads (3–15 headlines, 2–4 descriptions), phrase-match keywords, and location targeting by country or by named city or region.

## Comments

Comment reading and replies work on Facebook Pages and Instagram professional accounts. **Reconnect** existing accounts after upgrading, because new permissions are needed:

- Facebook: `pages_read_user_content` and `pages_manage_engagement`
- Instagram: `instagram_manage_comments`

Comments are checked every 10 minutes (configurable) on posts from the last 14 days. Claude sorts each one into doubt, registration, pricing, complaint, praise, spam or other:

- **Praise and simple doubts** are answered automatically when Claude is confident and the answer comes only from your business profile. There's an hourly limit.
- **Registration, pricing and complaints** are drafted and wait for approval. Registration and complaint comments also send a dashboard notification.
- **Spam** is hidden from the list and never answered.

LinkedIn comments are not supported.

## Learning

Metrics are collected every 6 hours for posts published in the last 45 days. Each post gets a score:

- **Engagement:** likes or reactions + 2 × comments + 3 × shares + 2 × positive comments − 3 × negative comments.
- **Score:** that engagement relative to the typical (median) post on the same platform.

Once at least 4 published posts have metrics, the weekly analysis compares the best and weakest posts. It then rewrites the guidance that's added to every content prompt. **Insights** shows the top post, the findings behind each change, and a history where any earlier version can be restored.
