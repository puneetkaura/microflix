# Microflix

Microflix Stripe hackathon project

[![Built with Cookiecutter Django](https://img.shields.io/badge/built%20with-Cookiecutter%20Django-ff69b4.svg?logo=cookiecutter)](https://github.com/cookiecutter/cookiecutter-django/)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

The demo catalog features open films by [Blender Studio and the Blender Foundation](https://studio.blender.org/films/). Cover images are resized from each film’s official page, and playback streams from the [Blender video archive](https://video.blender.org/).

## Settings

Moved to [settings](https://cookiecutter-django.readthedocs.io/en/latest/1-getting-started/settings.html).

## Local Compose setup

On a new checkout, create the ignored local environment files before starting Compose:

```sh
mkdir -p .envs/.local
(umask 077; set -C; printf 'USE_DOCKER=yes\n' > .envs/.local/.django)
(umask 077; set -C; printf 'POSTGRES_HOST=postgres\nPOSTGRES_PORT=5432\nPOSTGRES_DB=microflix\nPOSTGRES_USER=microflix\nPOSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 24)" > .envs/.local/.postgres)
docker compose -f docker-compose.local.yml up --build
```

## Basic Commands

### Setting Up Your Users

- To create a **normal user account**, just go to Sign Up and fill out the form. Once you submit it, you'll see a "Verify Your E-mail Address" page. Go to your console to see a simulated email verification message. Copy the link into your browser. Now the user's email should be verified and ready to go.

- To create a **superuser account**, use this command:

      uv run python manage.py createsuperuser

For convenience, you can keep your normal user logged in on Chrome and your superuser logged in on Firefox (or similar), so that you can see how the site behaves for both kinds of users.

### Type checks

Running type checks with mypy:

    uv run mypy microflix

### Test coverage

To run the tests, check your test coverage, and generate an HTML coverage report:

    uv run coverage run -m pytest
    uv run coverage html
    uv run open htmlcov/index.html

#### Running tests with pytest

    uv run pytest

### Live reloading and Sass CSS compilation

Moved to [Live reloading and SASS compilation](https://cookiecutter-django.readthedocs.io/en/latest/2-local-development/developing-locally.html#using-webpack-or-gulp).

## Production deployment on microflix.site

Microflix has its own Compose project, Nginx container, media volume and TLS
certificate volume. Gunicorn runs two workers. Django uses the external
`microflix` PostgreSQL database and its default per-process memory cache.
Keep the server's private `.env` and `.envs/.production/` files outside Git.
On a fresh server, provision those files from your secret store before running
Compose. The Django environment needs `DJANGO_SECRET_KEY` and `DJANGO_ADMIN_URL`;
the database environment needs `DATABASE_URL`, `POSTGRES_HOST`, `POSTGRES_PORT`
and `POSTGRES_USER`.

### Prepare before the event

Run these in one shell on the existing host. The Django service has no published
ports, so it can start while FomoRes is serving traffic.

```sh
micro() { docker compose -f /root/apps/microflix/docker-compose.production.yml "$@"; }
fomo() { docker compose -f /root/apps/fomo_res/docker-compose.production.yml "$@"; }
micro config --quiet
micro build
micro up -d django
micro exec -T django python manage.py migrate --noinput
micro exec -T django python manage.py shell -c "from django.contrib.sites.models import Site; from django.conf import settings; Site.objects.filter(pk=settings.SITE_ID).update(domain='microflix.site', name='Microflix')"
```

Confirm that both `microflix.site` and `www.microflix.site` resolve to the
server before requesting the first certificate.

### Switch public traffic

Stopping the FomoRes proxy takes all sites behind it offline. Its application,
workers and database can stay running during the event. Pause its certificate
renewal timer while its proxy is stopped.

```sh
systemctl disable --now fomo-certbot.timer
fomo stop nginx
micro up -d nginx
micro run --rm certbot certonly --webroot -w /var/www/certbot --cert-name microflix.site -d microflix.site -d www.microflix.site
micro restart nginx
curl --fail --silent --show-error --output /dev/null https://microflix.site/
curl --head https://www.microflix.site/
```

Certbot reuses the existing Let’s Encrypt account through a read-only mount of
the account directory from the FomoRes certificate volume. Microflix stores its
certificates and renewal state in its own volume. Nginx serves HTTP
challenges immediately and enables HTTPS after restarting with the certificate.
The www hostname redirects to the apex. If issuance or either public check
fails, use the rollback below. For a longer deployment, install the included
`microflix-certbot.service` and `.timer` from `compose/production/certbot/`
in `/etc/systemd/system/`, run `systemctl daemon-reload`, and enable the timer.

### Restore FomoRes after the event

If you enabled the optional Microflix renewal timer, disable it first with
`systemctl disable --now microflix-certbot.timer`. Then run:

```sh
micro stop
fomo start nginx
fomo exec -T nginx nginx -t
systemctl enable --now fomo-certbot.timer
```

Check the original FomoRes HTTPS URL. Both projects retain their containers,
volumes and certificates for their next start.

### Viewer styles

Use `microflix/templates/pages/viewer_base.html` for custom Microflix screens. The homepage, inline login form, and Browse use this Tailwind CSS and daisyUI layout. Django and allauth screens use their existing templates. Edit `frontend/viewer.css` or the viewer templates, then regenerate the checked-in Django stylesheet before building the Compose image.

```sh
cd frontend
npm ci
npm run build
```
