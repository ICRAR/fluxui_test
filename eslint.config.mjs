import globals from "globals";
import eslint from "@eslint/js";

export default [
  eslint.configs.recommended,
  {
    files: ["fluxui/**/*.js"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
      globals: globals.browser,
    },
    rules: {
      curly: ["error", "all"],
      eqeqeq: ["error", "always"],
    },
  },
];
