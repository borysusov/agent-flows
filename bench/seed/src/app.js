import express from "express";
import { ValidationError } from "./validate.js";

/**
 * The REST API. Errors are JSON: { "error": "<message>" }.
 * @param {{ store: ReturnType<import("./store.js").createStore> }} deps
 */
export function createApp({ store }) {
  const app = express();
  app.use(express.json());

  app.post("/bookmarks", (req, res) => {
    res.status(201).json(store.add(req.body ?? {}));
  });

  app.get("/bookmarks", (req, res) => {
    res.json(store.find());
  });

  app.get("/bookmarks/:id", (req, res) => {
    const bookmark = store.get(Number(req.params.id));
    if (!bookmark) return res.status(404).json({ error: "bookmark not found" });
    res.json(bookmark);
  });

  app.use((err, req, res, next) => {
    if (err instanceof ValidationError) return res.status(400).json({ error: err.message });
    if (err.type === "entity.parse.failed") return res.status(400).json({ error: "invalid JSON" });
    next(err);
  });

  return app;
}
