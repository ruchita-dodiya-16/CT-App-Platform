// Admin routes with intentional missing authentication for E2E tests
const express = require('express');
const router = express.Router();

// Intentional vulnerability: no auth middleware on admin endpoint
router.get('/admin/users', (req, res) => {
  res.json({ users: getAllUsers() });
});

router.delete('/admin/users/:id', (req, res) => {
  deleteUser(req.params.id);
  res.json({ ok: true });
});

module.exports = router;
