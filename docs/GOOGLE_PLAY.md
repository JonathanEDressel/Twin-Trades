# Google Play release checklist

What the code expects on the Google side, and the store steps only you can do.

## 1. Account and policy (do first, takes longest)
- [ ] **Organization** developer account: stock trading apps must be published by an organization. Have a D-U-N-S number ready; the account's details must match the Dun & Bradstreet profile.
- [ ] **Financial features declaration** (Play Console → Policy → App content). Declare stock trading and linking third-party brokerage accounts.
- [ ] **Data safety** form. The app collects:
  - account info (email, name, optional phone);
  - financial info (orders, holdings, purchase history);
  - credentials: brokerage sign-ins, sealed and protected by a key that stays on the device;
  - device ids (push token);
  - app activity (security logs with IP).

  The form must also say:
  - encrypted in transit: yes;
  - users can ask for deletion: yes;
  - nothing is sold or used for advertising.
- [ ] **Privacy policy URL**: `https://<api host>/legal/privacy`. The page is a draft: have counsel review it and remove the draft notice (`backend/app/templates/legal/privacy.html`).
- [ ] **Account deletion URL**: `https://<api host>/legal/delete-account`.
- [ ] Content rating questionnaire, target audience 18+.
- [ ] Reviewer access (App content → App access):
  - a test account: `poetry run python -m scripts.seed_review_account --email review@<your domain>` (simulated trading on, live off, no subscription needed; prints the password);
  - a short video of linking Robinhood/Fidelity and approving a batch;
  - in the notes, say the direct connectors are unofficial and used only while the user is present.

## 2. Products (Monetize → Products)
Use exactly these ids (the server's `Plans.py`; the same ids as the App Store):

| Type | Product id | Base plan id | Price |
|---|---|---|---|
| Subscription | `com.twintrades.app.monthly` | `monthly` (auto-renewing, 1 month) | $8.99 |
| Subscription | `com.twintrades.app.annual` | `annual` (auto-renewing, 1 year) | $89.99 |
| One-time product | `com.twintrades.app.lifetime` | none | $270 |

Activate each base plan. Prices in `Plans.py` are for records and revenue only; keep the two in step.

## 3. Server access to Google Play
1. In Google Cloud, create a project and enable **Google Play Android Developer API**.
2. Create a **service account**, then create a JSON key for it. Save the key as `backend/secrets/google-play-service-account.json`. The `secrets/` folder is gitignored; never commit the key.
3. In Play Console → Users and permissions, invite the service account's email. Give it **View financial data** and **Manage orders and subscriptions**, for this app only.
4. Set `GOOGLE_PLAY_PACKAGE_NAME=com.twintrades.app` and `GOOGLE_SERVICE_ACCOUNT_FILE`. Permissions can take up to 24 hours to apply.

## 4. Real-time developer notifications
1. Create a Pub/Sub **topic** (e.g. `play-billing`). Grant `google-play-developer-notifications@system.gserviceaccount.com` the **Pub/Sub Publisher** role on it.
2. Create a **push subscription** on that topic:
   - Endpoint: `https://<api host>/webhooks/google`.
   - Enable authentication with a service account you create for it (e.g. `pubsub-push@<project>.iam.gserviceaccount.com`).
   - Audience: the endpoint URL.
   - Acknowledgement deadline: 60 s.
3. Server settings:
   - `GOOGLE_PUBSUB_AUDIENCE` is the audience above.
   - `GOOGLE_PUBSUB_SERVICE_ACCOUNT` is that push service account's email. Without both, the webhook refuses everything (fails closed).
4. In Play Console → Monetize → Monetization setup, set the topic `projects/<project>/topics/play-billing` and click **Send test notification**. The admin Subscriptions screen should show a `TEST` notice.

The webhook only learns *which* purchase changed: it always asks Google for the current state. When Google can't be reached it answers 503, so Pub/Sub delivers the message again and nothing is lost.

## 5. Builds (EAS)
- `eas env:create --name EXPO_PUBLIC_API_URL --value https://<api host> --environment preview` (and `production`). A release build without an https address refuses every request.
- `eas build -p android --profile preview` gives an APK to install. `--profile production` gives the AAB for Play.
- `eas submit -p android --profile production` uploads to the **internal** track as a draft. The first upload must be made by hand in Play Console.

## 6. Testing purchases
- Add your Google account under Play Console → Settings → **License testing**. Purchases are free, and the server records them at $0 so they stay out of revenue.
- License-tester subscriptions renew every few minutes (monthly → 5 min), which exercises renewals and the webhook quickly.
- For webhook testing in development, Pub/Sub needs a public https URL. Use a tunnel (e.g. `cloudflared tunnel --url http://localhost:8000`) and point a test push subscription at it.
- Check each purchase:
  - a `subscriptions` row with `store = google` and `google_acknowledged = 1`;
  - one `payment_success` billing event;
  - cancelling in Play changes the status through the webhook.

## How a purchase flows
1. The app calls `GET /subscriptions/account-token`. It buys with `obfuscatedAccountId` set to that id, so the purchase is tied to the account.
2. Play returns a purchase token, and the app sends it to `POST /subscriptions/verify-google`.
3. The server asks Google, checks the product and the account id, stores the row, commits, then **acknowledges**. Google refunds anything not acknowledged within 3 days.
4. The app finishes the transaction. Lifetime is acknowledged, never consumed.
5. If the app closed before step 2, the next launch picks the purchase up (`startStore`). Failing that, the webhook records it from its account id, and the daily `SubscriptionSync` retries any acknowledgement that failed.
