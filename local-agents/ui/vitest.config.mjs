import { fileURLToPath } from "node:url";
import base from "../../src/kohakuterrarium-frontend/vitest.config.js";

const frontend = fileURLToPath(
  new URL("../../src/kohakuterrarium-frontend/", import.meta.url),
);
export default {
  ...base,
  root: frontend,
  resolve: {
    alias: [
      {
        find: /^\.\/shared\/vue\.js$/,
        replacement: `${frontend}node_modules/vue/dist/vue.esm-bundler.js`,
      },
      {
        find: /^\.\/shared\/sdk\.js$/,
        replacement: `${frontend}src/ext/sdk/mock.js`,
      },
      {
        find: /^vue$/,
        replacement: `${frontend}node_modules/vue/dist/vue.esm-bundler.js`,
      },
      {
        find: /^@vue\/test-utils$/,
        replacement: `${frontend}node_modules/@vue/test-utils/dist/vue-test-utils.esm-bundler.mjs`,
      },
      ...base.resolve.alias,
    ],
  },
  test: {
    ...base.test,
    include: ["../../local-agents/ui/*.test.js"],
    setupFiles: [],
  },
};
