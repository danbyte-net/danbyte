SHELL          := /bin/bash
PROJECT_DIR    := $(CURDIR)
SYSTEMD_DIR    := $(HOME)/.config/systemd/user
# Dedicated account the production services run under (rootless user-level
# systemd, rooted at ~/danbyte). Its home lives under /opt so the app lands at
# /opt/danbyte/danbyte. Override: `make service-user SERVICE_HOME=/var/lib/danbyte`.
SERVICE_USER   ?= danbyte
SERVICE_HOME   ?= /opt/danbyte
# Where the app writes danbyte.log + gunicorn logs (settings.LOGGING reads
# DANBYTE_LOG_DIR from .env; systemd still mirrors process output to journald).
LOG_DIR        ?= /var/log/danbyte
# Dev-only units. `danbyte-infra` runs Postgres + Redis in docker compose for a
# workstation; a production install provisions them natively (scripts/install.sh
# creates the role/database with psql), so these must NEVER be linked there -
# doing so left an idle, empty Postgres container on hosts that already had one.
DEV_SERVICES   := danbyte-mockups danbyte-infra danbyte-backend
# Units both dev and production run.
SHARED_SERVICES := danbyte-workers danbyte-fastlane danbyte-scheduler danbyte-docs
SERVICES       := $(DEV_SERVICES) $(SHARED_SERVICES)
# Timer-driven oneshots. Each has a .service + a .timer; the timer is what gets
# enabled. Every other periodic job runs in danbyte-scheduler (core/schedule.py):
# these four keep a timer for their sandbox, the upgrade, or the backups.
TIMERS         := danbyte-prune danbyte-auto-upgrade danbyte-acme-renew danbyte-backups
# Timers older releases installed for jobs the scheduler runs now. link-units
# takes their links away and scripts/retire-timers.sh the rest, so no job runs
# twice after an upgrade. Never reuse one of these names for a new timer.
RETIRED_TIMERS := danbyte-dispatch danbyte-materialise danbyte-utilization danbyte-alert-maintenance danbyte-discover danbyte-cleanup danbyte-drift-dispatch danbyte-drive-outposts danbyte-digest danbyte-hardware danbyte-certificate-expiry danbyte-document-linkcheck danbyte-task-reminders danbyte-external-sync danbyte-zabbix-sync danbyte-extmon-sync danbyte-search-reindex danbyte-scripts danbyte-rollups danbyte-sla danbyte-sla-burn danbyte-snmp-poll danbyte-eol-refresh danbyte-vuln-refresh danbyte-oxidized-sync danbyte-update-check danbyte-inventory
PY             := $(PROJECT_DIR)/.venv/bin/python

.PHONY: help install-services link-units retire-timers unit-hardening unit-hardening-status print-timers uninstall-services reload admin-link install-tls-unit uninstall-tls-unit host-sync root-tree-only \
        up down restart status logs logs-file \
        mockups-up mockups-down mockups-restart mockups-logs \
        docs-up docs-down docs-restart docs-logs docs-build schema \
        infra-up infra-down infra-restart infra-logs \
        backend-up backend-down backend-restart backend-logs \
        workers-up workers-down workers-restart workers-logs \
        fastlane-up fastlane-down fastlane-restart fastlane-logs \
        scheduler-up scheduler-down scheduler-restart scheduler-logs \
        migrate makemigrations superuser bootstrap seed-demo seed-fabric seed-floorplan-demo seed-building-demo shell test test-fast test-timings check \
        collectstatic install-prod-services prod-up prod-down prod-restart prod-logs \
        proxy-cert proxy-install proxy-reload proxy-uninstall \
        linger service-user cad-tools sbom lock lock-upgrade lock-check

help:
	@echo "Danbyte dev shortcuts"
	@echo ""
	@echo "  Setup"
	@echo "    make install-services    Symlink unit files into $(SYSTEMD_DIR)"
	@echo "    make uninstall-services  Remove the symlinks"
	@echo "    make reload              systemctl --user daemon-reload"
	@echo "    make admin-link          Put danbyte-admin on PATH as \`danbyte\`"
	@echo "    make install-tls-unit    Root path unit that applies a dropped site certificate"
	@echo "    make linger              Enable user-linger so services run when logged out"
	@echo "    make service-user        Create the '$(SERVICE_USER)' service user in $(SERVICE_HOME) (+linger, +your group)"
	@echo ""
	@echo "  Per service:  mockups-{up|down|restart|logs}  (same for infra, backend, workers)"
	@echo ""
	@echo "  All at once"
	@echo "    make up        Start mockups + infra + backend + workers"
	@echo "    make down      Stop them all"
	@echo "    make restart   Restart them all"
	@echo "    make status    Show systemctl status"
	@echo "    make logs      Tail journalctl for all"
	@echo ""
	@echo "  Django"
	@echo "    make migrate / makemigrations / superuser / shell / test / test-fast / check"
	@echo "    make cad-tools  Build LibreDWG's dwg2dxf into vendor/cad (DWG floor plans)"
	@echo "    make sbom       Write Danbyte's own CycloneDX SBOM to sbom.cdx.json"
	@echo "    make lock       Regenerate requirements.lock (hashes) from requirements.txt"
	@echo ""
	@echo "  Reverse proxy (everything on https/443)"
	@echo "    make proxy-install     One-time: nginx + self-signed cert + config"
	@echo "    make proxy-reload      Re-apply after editing the template"
	@echo "    make proxy-uninstall   Remove the danbyte nginx site"

# ---- service installation ----------------------------------------------------

# scripts/install.sh does this for a packaged install; a source checkout has
# no installer, so the same one-liner lives here rather than being a step
# everyone rediscovers. /usr/local/bin needs root - the rest of the Makefile
# does not, so this is its own target and not folded into install-services.
admin-link:
	@sudo ln -sfn $(PROJECT_DIR)/scripts/danbyte-admin /usr/local/bin/danbyte
	@echo "  danbyte -> $(PROJECT_DIR)/scripts/danbyte-admin"

# A production host (the installer linked danbyte-web) never gets the dev
# units: the runserver, the compose infra, the mockups. Linking them is how
# an upgrade's "restart everything" ends with two processes on :8000.
DEV_ONLY_SERVICES := danbyte-mockups danbyte-infra danbyte-backend danbyte-frontend
install-services:
	@mkdir -p $(SYSTEMD_DIR)
	@for s in $(SERVICES); do \
		if [ -e $(SYSTEMD_DIR)/danbyte-web.service ] && echo " $(DEV_ONLY_SERVICES) " | grep -q " $$s " ; then \
			continue ; \
		fi ; \
		ln -sfn $(PROJECT_DIR)/services/$$s.service $(SYSTEMD_DIR)/$$s.service ; \
		echo "  linked $$s.service" ; \
	done
	@for s in $(TIMERS); do \
		ln -sfn $(PROJECT_DIR)/services/$$s.service $(SYSTEMD_DIR)/$$s.service ; \
		ln -sfn $(PROJECT_DIR)/services/$$s.timer $(SYSTEMD_DIR)/$$s.timer ; \
		echo "  linked $$s.service + $$s.timer" ; \
	done
	@/bin/sh $(PROJECT_DIR)/scripts/retire-timers.sh
	@systemctl --user daemon-reload
	@/bin/sh $(PROJECT_DIR)/scripts/unit-hardening.sh
	@for s in $(TIMERS); do \
		systemctl --user enable --now $$s.timer ; \
	done
	@# A long-running service added after an install is linked above but
	@# nothing starts it - the upgrader before 0.16 restarts only the units it
	@# knew. The fast lane and the scheduler run on every install: start them.
	@systemctl --user enable --now danbyte-fastlane 2>/dev/null || true
	@systemctl --user enable --now danbyte-scheduler.service 2>/dev/null || true
	@echo ""
	@echo "Installed. Try:"
	@echo "    make mockups-up        # http://localhost:8080"

# What an upgrade links (scripts/upgrade/stage.sh): the same set as
# install-services, or install-prod-services on a host that runs gunicorn,
# but nothing is enabled or started - the stage decides what runs, and when.
# install-services keeps its behaviour: releases before 0.17 call it.
link-units:
	@mkdir -p $(SYSTEMD_DIR)
	@if [ -e $(SYSTEMD_DIR)/danbyte-web.service ]; then set="$(PROD_SERVICES)"; else set="$(SERVICES)"; fi; \
	for s in $$set; do \
		ln -sfn $(PROJECT_DIR)/services/$$s.service $(SYSTEMD_DIR)/$$s.service ; \
	done
	@for s in $(TIMERS); do \
		ln -sfn $(PROJECT_DIR)/services/$$s.service $(SYSTEMD_DIR)/$$s.service ; \
		ln -sfn $(PROJECT_DIR)/services/$$s.timer $(SYSTEMD_DIR)/$$s.timer ; \
	done
	@/bin/sh $(PROJECT_DIR)/scripts/retire-timers.sh links
	@systemctl --user daemon-reload
	@/bin/sh $(PROJECT_DIR)/scripts/unit-hardening.sh

# The timers older releases ran the scheduler's jobs from: stopped, disabled
# and unlinked (scripts/retire-timers.sh). install-services and the upgrade
# do it; by hand only on a host managed some other way.
retire-timers:
	@/bin/sh $(PROJECT_DIR)/scripts/retire-timers.sh

# The sandboxing drop-ins of the app units (#500), again: after a change to
# DANBYTE_UNIT_HARDENING or DANBYTE_UNIT_WRITABLE_PATHS in .env. Restart the
# units afterwards. unit-hardening-status shows what each unit has.
unit-hardening:
	@/bin/sh $(PROJECT_DIR)/scripts/unit-hardening.sh

unit-hardening-status:
	@/bin/sh $(PROJECT_DIR)/scripts/unit-hardening.sh status

print-timers:
	@echo $(TIMERS)

uninstall-services:
	@for s in $(SERVICES); do \
		rm -f $(SYSTEMD_DIR)/$$s.service ; \
	done
	@for s in $(TIMERS) $(RETIRED_TIMERS); do \
		systemctl --user disable --now $$s.timer 2>/dev/null || true ; \
		rm -f $(SYSTEMD_DIR)/$$s.service $(SYSTEMD_DIR)/$$s.timer ; \
	done
	@/bin/sh $(PROJECT_DIR)/scripts/unit-hardening.sh remove
	@echo "Removed."

reload:
	@systemctl --user daemon-reload

linger:
	@sudo loginctl enable-linger $(USER)
	@echo "User-linger enabled. Services will keep running after logout."

# One-shot: provision the dedicated service account the prod units run under.
# Its home is $(SERVICE_HOME) so the app lives at $(SERVICE_HOME)/danbyte.
# Run WITHOUT sudo (it calls sudo per-command, like `linger`). Idempotent.
service-user:
	@id -u $(SERVICE_USER) >/dev/null 2>&1 || \
		sudo adduser --disabled-password --gecos "Danbyte service" --home $(SERVICE_HOME) $(SERVICE_USER)
	@sudo loginctl enable-linger $(SERVICE_USER)
	@sudo usermod -aG $(SERVICE_USER) $(USER)
	@sudo install -d -o $(SERVICE_USER) -g $(SERVICE_USER) -m 755 $(LOG_DIR)
	@echo "Service user '$(SERVICE_USER)' ready in $(SERVICE_HOME): linger on, '$(USER)' added to the group."
	@echo "Log dir $(LOG_DIR) created (owned by $(SERVICE_USER))."
	@echo "Next: sudo machinectl shell $(SERVICE_USER)@   then clone into ~/danbyte ($(SERVICE_HOME)/danbyte)."

# ---- per-service shortcuts ---------------------------------------------------

mockups-up:       ; systemctl --user start danbyte-mockups
mockups-down:     ; systemctl --user stop danbyte-mockups
mockups-restart:  ; systemctl --user restart danbyte-mockups
mockups-logs:     ; journalctl --user -fu danbyte-mockups

infra-up:         ; systemctl --user start danbyte-infra
infra-down:       ; systemctl --user stop danbyte-infra
infra-restart:    ; systemctl --user restart danbyte-infra
infra-logs:       ; journalctl --user -fu danbyte-infra

backend-up:       ; systemctl --user start danbyte-backend
backend-down:     ; systemctl --user stop danbyte-backend
backend-restart:  ; systemctl --user restart danbyte-backend
backend-logs:     ; journalctl --user -fu danbyte-backend

workers-up:       ; systemctl --user start danbyte-workers
workers-down:     ; systemctl --user stop danbyte-workers
workers-restart:  ; systemctl --user restart danbyte-workers
workers-logs:     ; journalctl --user -fu danbyte-workers
fastlane-up:      ; systemctl --user start danbyte-fastlane
fastlane-down:    ; systemctl --user stop danbyte-fastlane
fastlane-restart: ; systemctl --user restart danbyte-fastlane
fastlane-logs:    ; journalctl --user -fu danbyte-fastlane
scheduler-up:     ; systemctl --user start danbyte-scheduler
scheduler-down:   ; systemctl --user stop danbyte-scheduler
scheduler-restart: ; systemctl --user restart danbyte-scheduler
scheduler-logs:   ; journalctl --user -fu danbyte-scheduler

docs-up:          ; systemctl --user start danbyte-docs
docs-down:        ; systemctl --user stop danbyte-docs
docs-restart:     ; systemctl --user restart danbyte-docs
docs-logs:        ; journalctl --user -fu danbyte-docs
docs-build:       ; .venv/bin/zensical build

# ---- OpenAPI schema ----------------------------------------------------------
# Generate the OpenAPI 3 schema to repo-root openapi.yaml - the committed source
# of truth the API reference site (api.danbyte.net) tracks, the same "repo is
# the source of truth" pattern as the docs. Regenerated + committed on each
# release (see .github/workflows/release.yml). Works airgapped; no live endpoint.
schema:           ; .venv/bin/python manage.py spectacular --file openapi.yaml --validate

# ---- tailwind ----------------------------------------------------------------
# Static Tailwind v3 build → design/tailwind.css, served from /static/.
# Replaces the Play CDN which JIT-compiled in the browser on every htmx
# swap and trashed INP. Run `make css` once after `npm install`; use
# `make css-watch` while editing templates.
css-install:      ; npm install
css:              ; npm run build:css
css-watch:        ; npm run watch:css

# ---- frontend (Vite + React + TanStack Start SSR) ---------------------------
# Lives in frontend/. In dev, `frontend-dev` runs the Vite dev server (:3000)
# which proxies /api to Django. In production, `frontend-build` emits the SSR
# bundle to frontend/dist (with .gz copies of the assets) and danbyte-frontend-prod
# serves its HTML (vite preview); nginx serves /assets/ from disk, routes
# /api, /ws, /static, /admin to Django and / to the frontend.
frontend-install: ; cd frontend && npm install
frontend-dev:     ; cd frontend && npm run dev
frontend-build:   ; cd frontend && npm run build

# ---- nginx reverse proxy (single-port 443) ----------------------------------
# Puts SPA (/), API (/api), admin (/admin) and docs (/docs) behind one HTTPS
# origin. Needs sudo (system nginx + bind 443). Self-signed cert by default;
# for a browser-trusted LAN cert install `mkcert` and point CERT/KEY at it.
#
#   make proxy-install     # one-time: install nginx, cert, config, reload
#   make proxy-reload      # re-apply the config after editing the template
#   make proxy-uninstall   # remove the danbyte site + reload
#
# Override the hostname/IP the cert + server_name use:
#   make proxy-install PROXY_HOST=danbyte.example.com
PROXY_HOST ?= $(shell hostname -I 2>/dev/null | awk '{print $$1}')
NGINX_TMPL := $(PROJECT_DIR)/deploy/nginx/danbyte.conf.template
NGINX_SITE := /etc/nginx/sites-available/danbyte.conf
STATIC_ROOT := $(PROJECT_DIR)/staticfiles
MEDIA_ROOT  := $(PROJECT_DIR)/media
CERT_DIR   := $(PROJECT_DIR)/deploy/nginx/certs
CERT       := /etc/ssl/danbyte/danbyte.crt
KEY        := /etc/ssl/danbyte/danbyte.key

proxy-cert:
	@mkdir -p $(CERT_DIR)
	@if [ ! -f $(CERT_DIR)/danbyte.crt ]; then \
	  echo "Generating self-signed cert for $(PROXY_HOST) ..." ; \
	  if echo "$(PROXY_HOST)" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$$'; then \
	    san="IP:$(PROXY_HOST),DNS:localhost" ; \
	  else \
	    san="DNS:$(PROXY_HOST),DNS:localhost" ; \
	  fi ; \
	  openssl req -x509 -nodes -newkey rsa:2048 -days 825 \
	    -keyout $(CERT_DIR)/danbyte.key -out $(CERT_DIR)/danbyte.crt \
	    -subj "/CN=$(PROXY_HOST)" -addext "subjectAltName=$$san" ; \
	else echo "Cert already exists in $(CERT_DIR) (delete to regenerate)." ; fi

# Render $(NGINX_TMPL) → $(NGINX_SITE), choosing the HTTP/2 form from the
# INSTALLED nginx version (detected at recipe time, so nginx is already present):
# 1.25.1+ gets a bare `listen … ssl` + standalone `http2 on;`; older nginx gets
# `listen … ssl http2`, where the standalone directive is a hard error. One
# template, no deprecation warning on new nginx, no breakage on old. Shared by
# proxy-install and proxy-reload so the two can't drift.
define RENDER_NGINX
ver=$$(nginx -v 2>&1 | sed -n 's|.*/\([0-9][0-9.]*\).*|\1|p'); \
if [ -n "$$ver" ] && [ "$$(printf '1.25.1\n%s\n' "$$ver" | sort -V | head -n1)" = "1.25.1" ]; then \
  h2l=""; h2d="    http2 on;"; \
else h2l=" http2"; h2d=""; fi; \
sed -e "s|@@SERVER_NAME@@|$(PROXY_HOST)|g" \
    -e "s|@@CERT@@|$(CERT)|g" \
    -e "s|@@KEY@@|$(KEY)|g" \
    -e "s|@@STATIC_ROOT@@|$(STATIC_ROOT)|g" \
    -e "s|@@MEDIA_ROOT@@|$(MEDIA_ROOT)|g" \
    -e "s|@@MAINTENANCE_ROOT@@|$(PROJECT_DIR)/deploy|g" \
    -e "s|@@FRONTEND_ROOT@@|$(PROJECT_DIR)/frontend/dist/client|g" \
    -e "s|@@H2_LISTEN@@|$$h2l|g" \
    -e "s|@@H2_DIRECTIVE@@|$$h2d|g" \
    $(NGINX_TMPL) | sudo tee $(NGINX_SITE) >/dev/null
endef

proxy-install: root-tree-only proxy-cert
	@command -v nginx >/dev/null || { echo "Installing nginx ..."; sudo apt-get update -qq && sudo apt-get install -y nginx; }
	@echo "Installing cert to /etc/ssl/danbyte ..."
	@sudo mkdir -p /etc/ssl/danbyte
	@sudo chmod 755 /etc/ssl/danbyte   # the certificate is public; root's umask must not hide it
	@sudo install -m 644 $(CERT_DIR)/danbyte.crt $(CERT)
	@sudo install -m 600 $(CERT_DIR)/danbyte.key $(KEY)
	@echo "Writing nginx site for host '$(PROXY_HOST)' ..."
	@$(RENDER_NGINX)
	@sudo mkdir -p /etc/nginx/sites-enabled
	@sudo ln -sfn $(NGINX_SITE) /etc/nginx/sites-enabled/danbyte.conf
	@sudo rm -f /etc/nginx/sites-enabled/default
	@sudo nginx -t && sudo systemctl enable --now nginx && sudo systemctl reload nginx
	@echo ""
	@echo "Proxy live → https://$(PROXY_HOST)/   (docs at /docs/, api at /api/)"
	@echo "Self-signed cert: your browser will warn once; accept it for the LAN."
	@echo "Make sure the dev servers are up:  make docs-up backend-up  +  make frontend-dev"

# ---- root steps: only from a tree root owns ----------------------------------
# install-tls-unit, host-sync and proxy-install/-reload run this tree's files
# as root or make them root's: the certificate unit's script, the nginx site,
# logrotate. Root runs only files that root owns, or that belong to whoever
# runs make on a checkout of their own. A production install's app directory
# belongs to the service account, and a file changed there would run as root
# (#287), so from such a tree they refuse. Use the unpacked bundle of the
# release that runs (sudo ./install.sh --host-only), or a checkout root made,
# with APP naming the install:
#   sudo git clone --depth 1 --branch vX.Y.Z <repository> /root/danbyte-vX.Y.Z
#   sudo make -C /root/danbyte-vX.Y.Z host-sync APP=/opt/danbyte/danbyte
# APP and HOST count only on the command line: a shell's own (zsh sets HOST)
# must not point the root steps somewhere else.
ROOT_APP  := $(if $(filter command line,$(origin APP)),$(APP),$(PROJECT_DIR))
ROOT_HOST := $(if $(filter command line,$(origin HOST)),$(HOST))
root-tree-only:
	@me=$${SUDO_UID:-$$(id -u)}; \
	bad=$$(find $(PROJECT_DIR)/Makefile $(PROJECT_DIR)/scripts $(PROJECT_DIR)/deploy \
	  ! -uid 0 ! -uid "$$me" -print -quit 2>/dev/null); \
	d=$(PROJECT_DIR); \
	while [ -z "$$bad" ] && [ "$$d" != / ]; do \
	  o=$$(stat -c %u "$$d"); [ "$$o" = 0 ] || [ "$$o" = "$$me" ] || bad=$$d; \
	  d=$$(dirname "$$d"); \
	done; \
	[ -z "$$bad" ] || { \
	  echo "make $(MAKECMDGOALS): $$bad belongs to $$(stat -c %U "$$bad"), not to root or you - root runs nothing from it." >&2; \
	  echo "  From the unpacked bundle of this release: sudo ./install.sh --host-only" >&2; \
	  echo "  Or from a checkout root made: sudo make -C <checkout> $(MAKECMDGOALS) APP=$(ROOT_APP)" >&2; \
	  exit 1; }

# The root path unit that applies a certificate pair the app drops in
# deploy/nginx/certs/ (Settings → Updates → Site certificate), for the
# install in APP. Needs sudo; install.sh does the same from the bundle. The
# unit runs a root-owned copy of the apply script, from this tree.
TLS_LIBEXEC := /usr/local/libexec/danbyte
install-tls-unit: root-tree-only
	@sudo install -d -o root -g root -m 755 $(TLS_LIBEXEC) /var/lib/danbyte-tls
	@sudo install -o root -g root -m 755 $(PROJECT_DIR)/scripts/danbyte-tls-apply.sh $(TLS_LIBEXEC)/danbyte-tls-apply.sh
	@owner=$$(stat -c %U $(ROOT_APP)); for u in path service; do \
		sed -e "s|@@APP@@|$(ROOT_APP)|g" -e "s|@@USER@@|$$owner|g" $(PROJECT_DIR)/deploy/systemd/danbyte-tls.$$u.template \
		  | sudo tee /etc/systemd/system/danbyte-tls.$$u >/dev/null ; \
	done
	@sudo systemctl daemon-reload
	@sudo systemctl enable --now danbyte-tls.path
	@# The drop folder is made by the app's user, as host-sync makes it: root
	@# never creates, chowns or chmods in the app's tree. One that user does
	@# not own (a proxy-install run as root) is that user's to move aside.
	@owner=$$(stat -c %U $(ROOT_APP)); certs=$(ROOT_APP)/deploy/nginx/certs; \
	if [ -e "$$certs" ] && [ "$$(stat -c %U "$$certs")" != "$$owner" ]; then \
	  echo "$$certs is not $$owner's: as $$owner, move it aside (mv $$certs $$certs.old) and run this again" >&2; \
	  exit 1; \
	fi; \
	sudo -u "$$owner" mkdir -p "$$certs" && sudo -u "$$owner" chmod 750 "$$certs"
	@echo "  danbyte-tls.path watches $(ROOT_APP)/deploy/nginx/certs/danbyte.apply"

uninstall-tls-unit:
	@sudo systemctl disable --now danbyte-tls.path 2>/dev/null || true
	@sudo rm -f /etc/systemd/system/danbyte-tls.path /etc/systemd/system/danbyte-tls.service
	@sudo rm -f $(TLS_LIBEXEC)/danbyte-tls-apply.sh
	@sudo systemctl daemon-reload

# What install.sh does as root after an upgrade - logrotate, the nginx site
# (re-rendered only while it is still what Danbyte rendered, with its live
# certificate and name, and put back if nginx -t refuses it) and the
# certificate unit - from this tree, for the install in APP. HOST names a
# new site (an existing one keeps its name unless given); ADOPT=1 takes the
# new render over a site edited by hand, keeping a backup.
host-sync: root-tree-only
	@sudo bash $(PROJECT_DIR)/scripts/host-sync.sh --app $(ROOT_APP) --user $$(stat -c %U $(ROOT_APP)) \
		--log-dir $(LOG_DIR) $(if $(ROOT_HOST),--host $(ROOT_HOST)) $(if $(ADOPT),--adopt)

proxy-reload: root-tree-only
	@$(RENDER_NGINX)
	@sudo nginx -t && sudo systemctl reload nginx && echo "Reloaded."

proxy-uninstall:
	@sudo rm -f /etc/nginx/sites-enabled/danbyte.conf $(NGINX_SITE)
	@sudo nginx -t && sudo systemctl reload nginx
	@echo "Removed the danbyte nginx site."

# ---- bulk --------------------------------------------------------------------

up:
	@systemctl --user start $(SERVICES)

down:
	@systemctl --user stop $(SERVICES)

restart:
	@systemctl --user restart $(SERVICES)

status:
	@systemctl --user status --no-pager $(SERVICES) 2>&1 | head -80

logs:
	@journalctl --user -f $(addprefix -u ,$(SERVICES))

# Tail the on-disk application logs (production; $(LOG_DIR)). journald still has
# per-service process output via `make logs`.
logs-file:
	@tail -n 100 -f $(LOG_DIR)/*.log

# ---- Django ------------------------------------------------------------------

migrate:
	@$(PY) manage.py migrate

makemigrations:
	@$(PY) manage.py makemigrations

# The ready-made database new installations start from
# (core/schema/new_install.sql.gz). About ten minutes; before a release.
new-install-schema:
	@$(PY) manage.py new_install_schema --write

superuser:
	@$(PY) manage.py createsuperuser

# Idempotent first-run setup: default Organization + Tenant, built-in Status
# catalog, and (if DJANGO_SUPERUSER_* are set) an admin user. Safe to re-run.
bootstrap:
	@$(PY) manage.py bootstrap

# Opt-in demo data (run `make bootstrap` first). Idempotent.
seed-demo:
	@$(PY) manage.py seed_demo
	@$(PY) manage.py seed_demo_172

# Opt-in demo leaf/spine EVPN fabric for the routing pages. Idempotent.
seed-fabric:
	@$(PY) manage.py seed_fabric

# Opt-in demo floor plan in one tenant: make seed-floorplan-demo TENANT=<slug>.
seed-floorplan-demo:
	@test -n "$(TENANT)" || { echo "Usage: make seed-floorplan-demo TENANT=<slug>"; exit 2; }
	@$(PY) manage.py seed_floorplan_demo --tenant "$(TENANT)"

# Opt-in demo building (aligned floor levels): make seed-building-demo TENANT=<slug>.
seed-building-demo:
	@test -n "$(TENANT)" || { echo "Usage: make seed-building-demo TENANT=<slug>"; exit 2; }
	@$(PY) manage.py seed_building_demo --tenant "$(TENANT)"

shell:
	@$(PY) manage.py shell

test:
	@$(PY) manage.py test

# The whole suite across every core (Django's --parallel; one test database
# per worker). PARALLEL=<n> to cap it, ARGS= for labels or --keepdb.
test-fast:
	@$(PY) manage.py test --noinput --parallel $(or $(PARALLEL),auto) $(ARGS)

# Re-measure seconds per test module (the whole suite, in parallel) into
# danbyte/test_timings.json, which balances the CI shards.
test-timings:
	@DANBYTE_TEST_TIMINGS=$(CURDIR)/danbyte/test_timings.json $(PY) manage.py test --noinput --parallel auto

coverage:
	@$(PY) -m coverage run --source='.' manage.py test
	@$(PY) -m coverage report

check:
	@$(PY) manage.py check

# DWG floor-plan drawings on a source checkout: LibreDWG's dwg2dxf, built
# static from the pinned release into vendor/cad - where a release bundle
# carries it and where settings look when DANBYTE_CAD_CONVERTER is unset.
# Needs a C toolchain, pkg-config, curl, xz and file; restart the workers after.
cad-tools:
	@sh deploy/cad/build-dwg2dxf.sh vendor/cad

# Danbyte's own SBOM (CycloneDX 1.6): the venv's packages for requirements.txt
# plus the SPA's runtime npm packages, to sbom.cdx.json where
# /api/system/sbom/ serves it. Release bundles and images ship one already.
sbom:
	@$(PY) scripts/release/sbom.py --output sbom.cdx.json

# requirements.lock: requirements.txt's floors resolved to exact versions with
# the sha256 of every file, for the platform the bundle ships (#451). `lock`
# keeps the versions already pinned and only resolves what requirements.txt
# changed; `lock-upgrade` moves every package to its newest release.
# `lock-check` fails when `lock` would change the file (CI runs it).
UV         ?= $(shell command -v uv 2>/dev/null || echo $(HOME)/.local/bin/uv)
LOCK_FLAGS := --generate-hashes --python-version 3.13 --python-platform x86_64-manylinux_2_28 \
              --custom-compile-command "make lock" --quiet
lock:
	@$(UV) pip compile requirements.txt $(LOCK_FLAGS) -o requirements.lock
lock-upgrade:
	@$(UV) pip compile requirements.txt $(LOCK_FLAGS) --upgrade -o requirements.lock
lock-check:
	@tmp=$$(mktemp) && cp requirements.lock $$tmp \
	  && $(UV) pip compile requirements.txt $(LOCK_FLAGS) -o $$tmp \
	  && diff -u requirements.lock $$tmp; rc=$$?; rm -f $$tmp; \
	  [ $$rc -eq 0 ] || { echo "requirements.lock is out of date: run make lock" >&2; exit 1; }

# Gather Django static (admin + DRF assets) into STATIC_ROOT so nginx serves
# them from disk in production (gunicorn doesn't serve static with DEBUG off).
collectstatic:
	@$(PY) manage.py collectstatic --noinput

# ---- production processes ----------------------------------------------------
# Production replaces the dev runserver/Vite-dev units with gunicorn (HTTP),
# daphne (websockets) and the built SSR frontend. Install + enable them with:
#   make install-prod-services
#   systemctl --user stop danbyte-backend danbyte-frontend   # the dev units
#   systemctl --user enable --now danbyte-web danbyte-ws danbyte-frontend-prod
# Everything a production host runs - web/ws/frontend plus the shared units.
# scripts/install.sh links ONLY these; it must not pull in DEV_SERVICES.
PROD_SERVICES := danbyte-web danbyte-ws danbyte-frontend-prod $(SHARED_SERVICES)

install-prod-services:
	@mkdir -p $(SYSTEMD_DIR)
	@for s in $(PROD_SERVICES); do \
		ln -sfn $(PROJECT_DIR)/services/$$s.service $(SYSTEMD_DIR)/$$s.service ; \
		echo "  linked $$s.service" ; \
	done
	@for s in $(TIMERS); do \
		ln -sfn $(PROJECT_DIR)/services/$$s.service $(SYSTEMD_DIR)/$$s.service ; \
		ln -sfn $(PROJECT_DIR)/services/$$s.timer $(SYSTEMD_DIR)/$$s.timer ; \
	done
	@/bin/sh $(PROJECT_DIR)/scripts/retire-timers.sh
	@systemctl --user daemon-reload
	@/bin/sh $(PROJECT_DIR)/scripts/unit-hardening.sh
	@for s in $(TIMERS); do \
		systemctl --user enable --now $$s.timer >/dev/null 2>&1 || true ; \
	done
	@# The periodic jobs: the retired timers above ran them until now.
	@systemctl --user enable --now danbyte-scheduler.service >/dev/null 2>&1 || true
	@echo "Linked. Build the frontend + collect static, then enable:"
	@echo "    make frontend-build collectstatic"
	@echo "    systemctl --user enable --now $(PROD_SERVICES)"

prod-up:    ; systemctl --user start $(PROD_SERVICES)
prod-down:  ; systemctl --user stop $(PROD_SERVICES)
prod-restart: ; systemctl --user restart $(PROD_SERVICES)
prod-logs:  ; journalctl --user -f -u danbyte-web -u danbyte-ws -u danbyte-frontend-prod
