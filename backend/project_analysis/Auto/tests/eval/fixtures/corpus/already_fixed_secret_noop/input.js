// Already uses process.env — no patch expected (eval corpus fixture)
const express = require("express");
const app = express();

const API_KEY = process.env.API_KEY ?? "";

app.get("/data", (req, res) => {
  res.json({ ok: true });
});

module.exports = app;
