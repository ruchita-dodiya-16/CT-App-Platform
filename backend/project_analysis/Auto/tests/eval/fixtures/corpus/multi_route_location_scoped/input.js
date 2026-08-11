// Multiple routes — only the targeted /admin route should be patched (eval corpus fixture)
const express = require("express");
const router = express.Router();
const { requireAuth } = require("./middleware");

function publicHandler(req, res) {
  res.json({ message: "public data" });
}

function adminHandler(req, res) {
  res.json({ message: "admin data" });
}

function healthHandler(req, res) {
  res.json({ status: "ok" });
}

router.get("/public", publicHandler);
router.get("/admin", adminHandler);
router.get("/health", healthHandler);

module.exports = router;
