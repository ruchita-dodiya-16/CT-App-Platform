// Secret-like string only in an import specifier — no patch expected (eval corpus fixture)
const express = require("express");
const secretModule = require("./secret-token-provider");

const app = express();

app.get("/health", (req, res) => {
  res.json({ ok: true });
});

module.exports = app;
