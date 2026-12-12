import js from "@eslint/js";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";
import tseslint from "typescript-eslint";

export default tseslint.config(
  { ignores: ["dist", "node_modules", "coverage"] },
  {
    files: ["**/*.{ts,tsx}"],
    extends: [js.configs.recommended, ...tseslint.configs.recommended],
    languageOptions: { ecmaVersion: 2022, globals: { ...globals.browser, ...globals.node } },
    plugins: { "react-hooks": reactHooks },
    rules: {
      ...reactHooks.configs.recommended.rules,
      "@typescript-eslint/no-explicit-any": "error",
      "@typescript-eslint/no-unused-vars": ["error", { argsIgnorePattern: "^_" }],
      "no-eval": "error",
      "no-implied-eval": "error",
      // Text from the papers is data: it is only ever rendered as a text node.
      "no-restricted-syntax": [
        "error",
        { selector: "JSXAttribute[name.name='dangerouslySetInnerHTML']", message: "Paper text is data: render it as text nodes only." },
        { selector: "MemberExpression[property.name='innerHTML']", message: "Never build HTML strings." },
        { selector: "MemberExpression[property.name='localStorage']", message: "Only src/lib/prefs.ts may use browser storage (display preferences)." },
        { selector: "MemberExpression[property.name='sessionStorage']", message: "Nothing is kept in browser storage." },
        { selector: "Identifier[name='localStorage']", message: "Nothing is kept in browser storage." },
        { selector: "Identifier[name='sessionStorage']", message: "Nothing is kept in browser storage." },
      ],
    },
  },
  {
    // The one file that may use browser storage: display preferences only (side bar, table columns, density).
    files: ["src/lib/prefs.ts"],
    rules: {
      "no-restricted-syntax": [
        "error",
        { selector: "MemberExpression[property.name='innerHTML']", message: "Never build HTML strings." },
        { selector: "MemberExpression[property.name='sessionStorage']", message: "Display preferences go to localStorage only." },
      ],
    },
  },
);
