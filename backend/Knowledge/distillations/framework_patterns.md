## Framework-aware threat detection guidance

**Purpose:** When you identify a framework in use, shift your analysis to the specific attack surfaces that framework exposes. Generic scanning misses these. Use this as a lens — not a checklist — to guide where to look and what to read.

---

### How to identify the framework
Check `package.json` (Next.js, Express), `requirements.txt` / `pyproject.toml` (Django, FastAPI), `pom.xml` / `build.gradle` (Spring Boot), import statements, and directory structure before starting analysis.

---

### Next.js / React

**Where real threats live:**
- Any route handler that reads `req.query`, `req.body`, or `searchParams` and passes values to a DB, external API, or file system without validation — injection TP.
- `middleware.ts`: read the `config.matcher`. Routes NOT matched by middleware have no auth enforcement — check every API route under `pages/api/` independently.
- `dangerouslySetInnerHTML` or `innerHTML` receiving any variable derived from user input or an external data fetch — XSS TP.
- `NEXT_PUBLIC_*` environment variables that contain keys or tokens — secrets TP.
- Server Actions (`"use server"`) in shared modules — verify these cannot be called without authentication from the client.
- `getServerSideProps` / `getStaticProps` using `params` or `query` to fetch data: look for IDOR (no ownership check on the returned record) and SSRF (user-controlled URLs passed to `fetch`).

**Key grep patterns:** `dangerouslySetInnerHTML`, `innerHTML`, `NEXT_PUBLIC_`, `req.query`, `searchParams.get(`, `"use server"`, `fetch(req`

---

### Django

**Where real threats live:**
- `raw()`, `extra(where=`, `cursor().execute(` with any variable derived from request input — SQLi TP. ORM `.filter()` / `.get()` is NOT a threat.
- View functions or class-based views missing `@login_required` / `LoginRequiredMixin` / `permission_classes` that handle user-owned data — auth TP.
- `mark_safe(` or `| safe` filter applied to any variable derived from user input — XSS TP.
- `@csrf_exempt` on a state-changing endpoint (POST/PUT/DELETE) — CSRF TP.
- `DEBUG = True` or `SECRET_KEY` hardcoded in `settings.py` — misconfiguration TP.
- `ALLOWED_HOSTS` containing `'*'` in a file that appears to be a production config — misconfiguration TP.

**Key grep patterns:** `raw(`, `.execute(`, `mark_safe(`, `@csrf_exempt`, `DEBUG = True`, `SECRET_KEY =`, `ALLOWED_HOSTS`

---

### Express.js (Node.js)

**Where real threats live:**
- `req.query`, `req.body`, `req.params` values passed to `db.query(`, `exec(`, `spawn(`, `eval(`, `fs.readFile(` — injection TP.
- Routes without `app.use(authenticate)` or equivalent middleware, especially `/api/` prefixes — auth TP. Express does not apply middleware globally unless explicitly mounted.
- `res.setHeader('Access-Control-Allow-Origin', '*')` alongside `credentials: true` or session cookies — CORS TP.
- `express-session` with `httpOnly: false`, `secure: false`, or a hardcoded `secret` string — session security TP.
- No rate limiting on `/login`, `/register`, `/reset-password` — brute-force TP.
- `app.use(express.static(path))` serving a directory that contains `.env` or config files — disclosure TP.

**Key grep patterns:** `req.query`, `req.body`, `exec(`, `eval(`, `express-session`, `Access-Control-Allow-Origin`, `express.static(`

---

### Spring Boot (Java)

**Where real threats live:**
- `@RestController` or `@Controller` methods with no `@PreAuthorize`, `@Secured`, or filter-chain `authenticated()` — auth TP. A security filter chain with `.anyRequest().permitAll()` negates all method-level security.
- Spring Actuator: if `management.endpoints.web.exposure.include=*` or sensitive actuator endpoints (`/actuator/env`, `/actuator/heapdump`, `/actuator/beans`) are reachable without auth — info disclosure / RCE TP.
- `@CrossOrigin(origins = "*")` on controllers that set cookies or expect Authorization headers — CORS TP.
- `NativeQuery` or `createNativeQuery(` with string concatenation using method parameters — SQLi TP. JPQL with `:param` is NOT a threat.
- `th:utext` in Thymeleaf templates with user-controlled data — XSS TP. `th:text` is safe.
- Hardcoded passwords in `application.properties` not sourced from `${ENV_VAR}` — secrets TP.

**Key grep patterns:** `createNativeQuery(`, `th:utext`, `@CrossOrigin`, `permitAll()`, `management.endpoints`, `@PreAuthorize`

---

### FastAPI (Python)

**Where real threats live:**
- `text(f"..."` or `session.execute(f"..."` in SQLAlchemy with any path/query parameter — SQLi TP. ORM `.where(Model.id == param)` is NOT a threat.
- Route functions with no `Depends(get_current_user)` or equivalent dependency that access user-owned resources — IDOR / auth TP.
- `open(user_input)` or `pathlib.Path(user_input)` used for file reads/writes — path traversal TP.
- `CORSMiddleware(allow_origins=["*"], allow_credentials=True)` — CORS TP.
- Background tasks or scheduled jobs that consume queue messages and pass them to sinks without validation — injection TP (same rules, different entry point).

**Key grep patterns:** `text(f`, `.execute(f`, `open(`, `Depends(`, `allow_origins`, `allow_credentials`

---

### Cross-framework threat patterns

These apply regardless of framework. When you find any of the above, also check:

1. **Ownership enforcement:** Authentication ≠ authorization. An authenticated endpoint that fetches a resource by ID without checking `owner == current_user` is an IDOR TP in every framework.
2. **Framework middleware ≠ global coverage:** Middleware/filters/decorators applied at one layer often do not cover another. Always verify the specific route or handler in question has the protection, not just that the middleware exists somewhere.
3. **ORM safety boundary:** ORMs are safe only for parameterized operations. Any ORM method that accepts a raw string fragment (`raw()`, `extra()`, `NativeQuery`, `text()`) is a potential injection sink.
4. **Environment variable leakage:** Any variable named `KEY`, `SECRET`, `TOKEN`, `PASSWORD`, `CREDENTIAL` that is hardcoded (not read from environment at runtime) is a secrets TP.
