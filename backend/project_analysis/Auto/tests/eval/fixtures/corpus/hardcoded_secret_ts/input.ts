// TypeScript service — hardcoded JWT secret (eval corpus fixture)
import express from "express";

const app = express();

const JWT_SECRET = "super_secret_jwt_token_value";

app.get("/profile", (req, res) => {
  res.json({ ok: true });
});

export default app;
