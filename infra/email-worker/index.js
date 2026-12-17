// The entry file exports the handler and nothing else: the Workers runtime refuses to start when an entry
// file also exports plain values such as numbers. The logic and its constants are in handler.js.
import { handle } from "./handler.js";

export default {
  async email(message, env) {
    await handle(message, env);
  },
};
