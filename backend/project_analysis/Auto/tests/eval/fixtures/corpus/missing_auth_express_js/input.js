// Express router — /admin route missing auth middleware (eval corpus fixture)
const express = require("express");
const router = express.Router();

function adminHandler(req, res) {
  res.json({ message: "admin data" });
}

router.get("/admin", adminHandler);

module.exports = router;
