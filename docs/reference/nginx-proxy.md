---
icon: lucide/route
---

# Dev proxy

In development, each part has its own port. An nginx in front puts them on one address with HTTPS, as in production. You don't need it for most work.

| Address | Goes to |
|---|---|
| `/` | Vite, port 3000 |
| `/api/`, `/admin/` | Django, port 8000 |
| `/docs/` | The docs, port 8001 |

## Install {#install}

```bash
make proxy-install PROXY_HOST=danbyte.example.lan
make backend-up docs-up
make frontend-dev
```

It installs nginx, makes a self-signed certificate and writes the site. It only works in a checkout that is yours or root's.

| Command | |
|---|---|
| `make proxy-reload` | After you changed `deploy/nginx/danbyte.conf.template`. Never edit the installed copy {: #how-its-wired } |
| `make proxy-cert` | A new certificate |
| `make proxy-uninstall` | Removes the site |

- If pages don't reload by themselves, use `http://<host>:3000`: Vite's connection expects that port.
- Keep the lines `if ($request_method …)` in the location for maintenance. nginx can't answer a `POST` with a file, and would say 405 instead of 503.
