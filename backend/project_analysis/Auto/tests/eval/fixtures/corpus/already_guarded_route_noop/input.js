// Route already has authMiddleware — no duplicate insertion expected (eval corpus fixture)
const express = require("express");
const router = express.Router();

const authMiddleware = (req, res, next) => next();

function adminHandler(req, res) {
  res.json({ message: "admin data" });
}

router.get("/admin", authMiddleware, adminHandler);

module.exports = router;
