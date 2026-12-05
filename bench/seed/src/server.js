import { createApp } from "./app.js";
import { createStore } from "./store.js";

const store = createStore({ file: process.env.BOOKMARKS_FILE ?? "bookmarks.json" });
const port = Number(process.env.PORT ?? 3000);
createApp({ store }).listen(port);
