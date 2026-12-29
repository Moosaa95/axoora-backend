# Deploying Axoora Backend to DigitalOcean (Production)

This setup lets you run:
- **DigitalOcean Droplet** → **Live Production** (`https://api.axoora.ai`, always-on PostgreSQL 16 + Django Gunicorn + automatic Let's Encrypt HTTPS via Caddy)
- **Render** → **Dev & Testing** (continues working automatically via `render.yaml` & `build.sh` with zero conflicts)

---

## 1. Create a DigitalOcean Droplet

1. In DigitalOcean, click **Create → Droplets**.
2. Choose:
   - **Region:** Frankfurt (`FRA1`) or London (`LON1`) — lowest latency to Nigeria.
   - **Image:** Ubuntu **24.04 LTS** (x64).
   - **Size:** Basic Regular — **2 GB RAM / 1 vCPU** (\$12/mo) recommended (1 GB works for light traffic).
   - **Authentication:** SSH Key (recommended).
3. In **Networking → Firewalls** (or via `ufw` below), allow **SSH (22)**, **HTTP (80)**, and **HTTPS (443)**.

---

## 2. Point Your API Domain DNS

In your DNS provider (Cloudflare, Namecheap, DigitalOcean DNS, etc.), add an **A Record**:
- **Host / Name:** `api` (for `api.axoora.ai`)
- **Value:** `<YOUR_DROPLET_IPV4>`
- **TTL:** Auto / 300s

*(If using Cloudflare, set proxy to **DNS Only / Grey Cloud** initially so Caddy can issue the Let's Encrypt certificate cleanly, or set SSL mode to **Full (Strict)**.)*

---

## 3. One-Time Server Setup (SSH into Droplet)

```bash
ssh root@<YOUR_DROPLET_IPV4>

# Install Docker + Docker Compose plugin
curl -fsSL https://get.docker.com | sh

# Open Firewall for SSH, HTTP, HTTPS
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable

# Clone the backend repo
mkdir -p /opt/axoora && cd /opt/axoora
git clone https://github.com/Moosaa95/axoora-backend.git backend
cd backend
```

---

## 4. Configure Production Environment & Launch

```bash
cp .env.production.example .env.production

# Generate a strong SECRET_KEY
python3 -c "import secrets; print(secrets.token_urlsafe(50))"

# Edit .env.production and fill in:
# - API_DOMAIN=api.axoora.ai
# - SECRET_KEY=...
# - POSTGRES_PASSWORD=...
# - DJANGO_SUPERUSER_PASSWORD=...
# - GROQ_API_KEY / OPENAI_API_KEY / GEMINI_API_KEY
# - EMAIL_HOST, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD (for waitlist & newsletter emails)
nano .env.production

# Launch everything (Postgres + Migrations + Seeding + Gunicorn + Automatic HTTPS)
chmod +x deploy.sh
./deploy.sh
```

Verify it's live:
```bash
curl https://api.axoora.ai/health/
```

---

## 5. Connect Live Frontend (Vercel) to DigitalOcean

In your **Vercel Project → Settings → Environment Variables**:
- **Production environment:** Set `NEXT_PUBLIC_API_URL` = `https://api.axoora.ai`
- **Preview / Development environments:** Keep `NEXT_PUBLIC_API_URL` = `https://<your-render-service>.onrender.com`

Redeploy Production on Vercel. Now:
- Live users on `axoora.ai` hit your fast, always-on **DigitalOcean** server.
- Dev/staging previews continue testing against **Render**.

---

## Day-to-Day Operations on DigitalOcean

```bash
cd /opt/axoora/backend

# Pull latest code, auto-backup Postgres, rebuild & zero-fuss restart:
./deploy.sh

# View live logs:
docker compose --env-file .env.production -f docker-compose.prod.yml logs -f backend

# Run a Django management command:
docker exec -it axoora-backend python manage.py sync_rag_knowledge

# Restore a backup if ever needed:
gunzip -c backups/axooradb-YYYYMMDD-HHMMSS.sql.gz | docker exec -i axoora-postgres psql -U axoora axooradb
```
