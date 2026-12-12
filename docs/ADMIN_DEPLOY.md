# Admin dashboard: build and deploy

The admin dashboard (`admin/`) is a static single-page app. It is hosted on a
private S3 bucket behind CloudFront at `admin.<domain>`, separate from the mobile
app and the API. Everything below assumes the API runs at `https://api.<domain>`.

Nothing secret is in the dashboard: it holds no keys, and only two public build
settings exist. Every check (role, two-factor, step-up) happens on the API.

## 1. Backend settings

On the API servers (`backend/.env`):

```
ADMIN_ORIGIN=https://admin.<domain>
```

`ADMIN_ORIGIN` must be an exact `https://` origin in production (the server refuses
to start otherwise). CORS then allows only `FRONTEND_URL` and `ADMIN_ORIGIN`, the
methods the API uses and the headers `Authorization`, `Content-Type`, `Accept`,
`X-Step-Up-Token`, `X-Request-ID` and `X-Device-Key`. No cookies are used
(`allow_credentials` is off).

Run the migrations (`alembic upgrade head`) before deploying the dashboard: admin
two-factor (`a2c4e6f8b0d1`) and single-use step-up tokens (`b3d5f7a9c1e2`).

Every `admin` and `ultimate_admin` account must set up an authenticator app at its
first dashboard sign-in. If a site admin loses theirs and no other site admin can
reset it from the dashboard, run on a server (dry run without `--apply`):

```
python -m scripts.reset_mfa --email someone@example.com --apply
```

## 2. Build

```
cd admin
npm ci
VITE_API_URL=https://api.<domain> VITE_APP_ENV=production npm run build
```

- `VITE_API_URL` and `VITE_APP_ENV` are the only settings, and both end up in the
  JavaScript anyone can download. Never add a secret with a `VITE_` prefix.
- Outside development the dashboard refuses to send anything unless
  `VITE_API_URL` is `https://`.
- `npm run build` type-checks, builds without source maps, and then runs
  `scripts/check-dist.mjs`, which fails on any `.map` file, `sourceMappingURL`,
  inline `<script>` or `style`, a missing `noindex`, or anything that looks like a
  key.

## 3. Create the hosting (once)

The stack must be in **us-east-1** (CloudFront certificates and CloudFront WAF
rules live there).

1. Request an ACM certificate for `admin.<domain>` in us-east-1 and validate it
   through DNS.
2. Deploy `admin/deploy/cloudfront.yml`:

   ```
   aws cloudformation deploy --region us-east-1 \
     --stack-name twintrades-admin \
     --template-file admin/deploy/cloudfront.yml \
     --parameter-overrides \
       DomainName=admin.<domain> \
       ApiOrigin=https://api.<domain> \
       CertificateArn=arn:aws:acm:us-east-1:<account>:certificate/<id> \
       EnableIpAllowlist=false
   ```

3. Point `admin.<domain>` at the `DistributionDomain` output (Route 53 alias, or a
   CNAME).

What the stack sets up:

| Piece | Setting |
|---|---|
| S3 bucket | Private (all public access blocked, ACLs off), encrypted, versioned (old versions kept 30 days), HTTPS-only bucket policy. Only this distribution can read it (Origin Access Control). |
| CloudFront | `admin.<domain>` only, HTTP redirected to HTTPS, TLS 1.2+ (`TLSv1.2_2021`), HTTP/2 and 3. |
| Caching | `/assets/*` (content-hashed file names) cached long; everything else, including `index.html`, not cached, so a deploy shows at once. |
| Routing | A CloudFront Function serves `index.html` for paths without a file extension (client-side routes), so real 403/404s from S3 aren't hidden. |
| Headers | See below. |

### Response headers (CloudFront response headers policy)

| Header | Value |
|---|---|
| `Content-Security-Policy` | `default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src https://api.<domain>; manifest-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'; upgrade-insecure-requests` |
| `Strict-Transport-Security` | `max-age=63072000; includeSubDomains; preload` |
| `X-Content-Type-Options` | `nosniff` |
| `X-Frame-Options` | `DENY` |
| `Referrer-Policy` | `no-referrer` |
| `X-Robots-Tag` | `noindex, nofollow` |
| `Permissions-Policy` | camera, microphone, geolocation, payment and USB off |
| `Cross-Origin-Opener-Policy` / `Cross-Origin-Resource-Policy` | `same-origin` |

The build has no inline scripts or styles (dialogs use the native `<dialog>`
element; nothing injects `<style>` tags), so this policy needs no `unsafe-inline`
and no nonces. `index.html` also carries `<meta name="robots" content="noindex,
nofollow">` and `robots.txt` disallows everything.

`includeSubDomains; preload` affects every subdomain of the registrable domain
if `admin.<domain>`'s parent is preloaded; make sure every subdomain serves HTTPS
before submitting the domain to the preload list.

## 4. Deploy a build

```
BUCKET=$(aws cloudformation describe-stacks --region us-east-1 --stack-name twintrades-admin \
  --query "Stacks[0].Outputs[?OutputKey=='BucketName'].OutputValue" --output text)
DIST=$(aws cloudformation describe-stacks --region us-east-1 --stack-name twintrades-admin \
  --query "Stacks[0].Outputs[?OutputKey=='DistributionId'].OutputValue" --output text)

# Hashed assets first, cached for a year.
aws s3 sync admin/dist/assets "s3://$BUCKET/assets" --delete \
  --cache-control "public, max-age=31536000, immutable"
# Then the entry point and robots.txt, never cached.
aws s3 cp admin/dist/index.html "s3://$BUCKET/index.html" --cache-control "no-cache"
aws s3 cp admin/dist/robots.txt "s3://$BUCKET/robots.txt" --cache-control "no-cache"
aws cloudfront create-invalidation --distribution-id "$DIST" --paths "/index.html" "/"
```

Never upload `.map` files (the build doesn't produce them and fails if one
appears). To roll back, upload the previous build's files the same way; old
asset files are kept by versioning for 30 days.

Check it:

```
curl -sI https://admin.<domain>/ | grep -iE "content-security|strict-transport|x-frame|referrer|x-content-type|x-robots"
curl -sI http://admin.<domain>/          # 301 to https
curl -sI https://admin.<domain>/users    # 200, index.html (client route)
```

In the browser's developer tools: no CSP violations in the console, and nothing
under Application → Local Storage, Session Storage or Cookies for the dashboard.

## 5. Optional: IP allowlist (AWS WAF)

Redeploy with `EnableIpAllowlist=true` and your office or VPN egress addresses:

```
  ... EnableIpAllowlist=true AllowedCidrs="198.51.100.7/32,203.0.113.0/28"
```

The web ACL blocks everything except those IPv4 ranges (IPv6 is turned off on the
distribution while the allowlist is on). Update the list by redeploying, or edit
the IP set in the WAF console.

This only hides the dashboard's files. The admin **API** routes are protected by
roles, two-factor and step-up, not by IP. To restrict them by IP as well, put the
same IP set on the API's own WAF (on its ALB or CloudFront) with a rule that blocks
requests whose path starts with `/admin` unless the source is allow-listed; keep
`/auth/*` open, since the mobile app signs in there too.

## 6. Local development

```
cd admin
cp .env.example .env.local     # VITE_API_URL=http://localhost:8000
npm ci
npm run dev                    # http://localhost:5173
```

In development the API already allows `http://localhost:5173` (and `4173` for
`npm run preview`). Set `ADMIN_ORIGIN` only for real deployments.
