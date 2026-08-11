// TypeScript Express router — /users route missing auth (eval corpus fixture)
import express, { Request, Response } from "express";

const router = express.Router();

function usersHandler(req: Request, res: Response): void {
  res.json({ users: [] });
}

router.get("/users", usersHandler);

export default router;
