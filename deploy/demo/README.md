# Packly competition demo: setup runbook

One Hetzner x86 VM running `deploy/compose.prod.yml` plus
`deploy/demo/compose.demo.yml`. The overlay adds PostgreSQL 16 + pgvector
and Redis 7, both TLS-only, on an internal network.
Production settings stay on throughout: `APP_ENV=production`, verified TLS
to the datastores, secure cookies, a Let's Encrypt certificate, Resend
email and ClamAV fail-closed scanning. The demo has no backups (no restic
repository). Never put real customer data in it.

## A. Founder steps (accounts and money). Do them in this order.

1. **Domain (about 10 min, about US$10–15/yr).** Buy one at any registrar,
   e.g. Cloudflare Registrar, Namecheap or Porkbun. You will use two
   subdomains: `demo.<domain>` for the app and `mail.<domain>` for sending.
2. **VM (about 5 min; check Hetzner's current price list).** In Hetzner Cloud Console:
   - Add Server: Location of your choice, **x86 (Intel/AMD)** (never Arm:
     the images are amd64-only), Image **Ubuntu 24.04**.
   - Type: any x86 plan with **at least 8 GB RAM and at least 40 GB disk**.
     Check the RAM and disk figures in the console's plan table; plan names
     and sizes change, so don't pick by name alone.
   - Add your SSH public key; on Windows create one with
     `ssh-keygen -t ed25519`, then paste `~/.ssh/id_ed25519.pub`.
   - Firewall: inbound TCP 22, 80, 443 only.
   - Note the public IPv4 address.
3. **DNS (about 2 min, then propagation).** At the registrar's DNS, add
   `A  demo  <VM IPv4>` (TTL 300). Add `AAAA` only if you configure IPv6 on
   the VM.
4. **Resend (about 15 min, free tier).**
   - Sign up at resend.com. Go to Domains → Add Domain → `mail.<domain>`.
   - Copy each DNS record Resend shows (the MX + TXT SPF records on
     `send.mail`, and the DKIM TXT `resend._domainkey.mail`) into your DNS.
     Click Verify and wait for **Verified**.
   - Add `TXT _dmarc.mail  "v=DMARC1; p=none;"`.
   - API Keys → Create → permission **Sending access**, domain
     `mail.<domain>`. Copy the `re_...` key.
   - Webhooks → Add endpoint `https://demo.<domain>/v1/webhooks/resend` with
     events `email.delivered`, `email.bounced`, `email.complained`,
     `email.failed`, `email.suppressed` and `email.delivery_delayed`. Copy
     its `whsec_...` signing secret.

   Keep the key and the secret only in the VM env file (step B4). Never put
   them in chat or in the repo.

## B. On the VM (about 30–45 min; most of it is image builds)

```bash
# B1. on the Windows machine: check the archive against the SHA-256 given in
#     the handoff (this file cannot contain its own archive's hash), then copy:
#       certutil -hashfile packly-demo-src-v3.tar.gz SHA256
scp packly-demo-src-v3.tar.gz root@<VM IP>:/root/
# B2. on the VM: check the same SHA-256 again, then unpack:
ssh root@<VM IP>
sha256sum /root/packly-demo-src-v3.tar.gz
mkdir -p /opt/packly/src && tar -xzf /root/packly-demo-src-v3.tar.gz -C /opt/packly/src
cd /opt/packly/src
bash deploy/demo/demo.sh bootstrap   # Docker, ufw, demo CA + datastore certs
bash deploy/demo/demo.sh secrets     # fresh random secrets -> /opt/packly/secrets/packly.env
# B4. edit the CHANGE_ME values (nano /opt/packly/secrets/packly.env):
#   PACKLY_SITE_ADDRESS=demo.<domain>
#   PACKLY_ACME_EMAIL=<your email>
#   RESEND_API_KEY=re_...
#   EMAIL_FROM=Packly <no-reply@mail.<domain>>
#   RESEND_WEBHOOK_SECRET=whsec_...
bash deploy/demo/demo.sh build       # builds api/web/clamav + demo postgres/redis here, pins image IDs
# B5. MANDATORY security gate on the images just built (pinned Grype, the
#     repository's unchanged policy). Must print "PASS" and exit 0. On FAIL,
#     STOP: do not run `up`, and report the output.
mkdir -p /opt/packly/scan
bash packly/scripts/scan_images.sh /opt/packly/scan \
  api=packly-api:demo web=packly-web:demo clamav=packly-clamav:demo \
  postgres=packly-demo-postgres:demo redis=packly-demo-redis:demo
bash deploy/demo/demo.sh up          # datastores -> preflight -> migrate -> start
bash deploy/demo/demo.sh check       # readiness, HTTPS, headers, blocked internal paths
```

`up` refuses to run while any `CHANGE_ME` is left. The production preflight
also rejects malformed Resend values. ClamAV needs a few minutes to download
its signatures after the first start. Until then uploads are refused, which
is the fail-closed behaviour.

## C. Acceptance (run from outside the VM, after `check` passes)

- Landing page in Arabic (RTL), no console errors.
- Email sign-in with two real mailboxes you control: a buyer org and a factory org.
- Buyer: create an RFQ. Factory: see it and send a quotation.
- Upload a gallery image: accepted once ClamAV is ready.
- `/readyz`, `/metrics`, `/docs` and `/openapi.json` return 404 publicly.
- Headers: CSP with a nonce, HSTS `max-age=300`.
- The Resend dashboard shows the webhook deliveries succeeding.

## Rollback / teardown

- Stop: `docker compose -f deploy/compose.prod.yml -f deploy/demo/compose.demo.yml --env-file /opt/packly/secrets/packly.env down`.
- To delete everything, destroy the VM in Hetzner, then revoke the Resend
  key and webhook.
