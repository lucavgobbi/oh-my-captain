import { get } from "./api.js";

const FIRST = 500;
const MAX = 30000;

/* Keeps one WebSocket open. `onStatus` gets "live", "reconnecting" or "refused". */
export function connect({ onMessage, onStatus }) {
  let delay = FIRST;
  let refused = false; // stays on screen through the retries
  const open = () => {
    const socket = new WebSocket(`ws://${location.host}/ws`);
    socket.addEventListener("open", () => {
      delay = FIRST;
      refused = false;
      onStatus("live");
    });
    socket.addEventListener("message", (event) => onMessage(JSON.parse(event.data)));
    socket.addEventListener("close", async () => {
      if (!refused) onStatus("reconnecting");
      setTimeout(open, delay);
      delay = Math.min(delay * 2, MAX);
      // A socket doesn't say why it was refused; a request does.
      try {
        await get("/api/themes");
      } catch (error) {
        refused = error.status === 403;
        if (refused) onStatus("refused");
      }
    });
  };
  open();
}
