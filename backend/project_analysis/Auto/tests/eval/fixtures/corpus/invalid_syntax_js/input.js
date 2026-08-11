// Intentionally invalid JavaScript — eval corpus fixture for error handling
const express = require("express"
const app = express();

const API_KEY = "sk_live_broken_syntax";

app.get("/data" (req res) => {
  res.json({ key: API_KEY });
}

module.exports = app
