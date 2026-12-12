import js from '@eslint/js';
import globals from 'globals';
import reactHooks from 'eslint-plugin-react-hooks';
import tseslint from 'typescript-eslint';

export default tseslint.config(
  { ignores: ['dist', 'coverage', 'node_modules'] },
  {
    files: ['**/*.{ts,tsx}'],
    extends: [js.configs.recommended, ...tseslint.configs.recommended],
    languageOptions: { ecmaVersion: 2022, globals: globals.browser },
    plugins: { 'react-hooks': reactHooks },
    rules: {
      ...reactHooks.configs.recommended.rules,
      // User-supplied data is rendered as text only.
      'no-restricted-syntax': [
        'error',
        {
          selector: "JSXAttribute[name.name='dangerouslySetInnerHTML']",
          message: 'Never use dangerouslySetInnerHTML: render data as text.',
        },
        {
          selector: "MemberExpression[property.name=/^(innerHTML|outerHTML)$/]",
          message: 'Never write HTML from strings.',
        },
        {
          selector: "CallExpression[callee.property.name='insertAdjacentHTML']",
          message: 'Never write HTML from strings.',
        },
      ],
      'no-eval': 'error',
      'no-implied-eval': 'error',
      'no-new-func': 'error',
      // Tokens live in memory only (src/auth/tokenStore.ts).
      'no-restricted-globals': [
        'error',
        { name: 'localStorage', message: 'No Web Storage: tokens and data stay in memory.' },
        { name: 'sessionStorage', message: 'No Web Storage: tokens and data stay in memory.' },
        { name: 'indexedDB', message: 'No client-side storage.' },
      ],
      'no-restricted-properties': [
        'error',
        { object: 'window', property: 'localStorage', message: 'No Web Storage.' },
        { object: 'window', property: 'sessionStorage', message: 'No Web Storage.' },
        { object: 'document', property: 'cookie', message: 'No cookies.' },
      ],
      'no-restricted-imports': [
        'error',
        {
          patterns: [
            {
              group: ['react-native', 'react-native-*', 'expo', 'expo-*', '@expo/*'],
              message: 'The admin app is web-only.',
            },
            {
              regex: '^@shared/(?!(models/[A-Za-z]+|services/api/(errors|timestamps))$)',
              message: 'Share only plain TypeScript from the mobile app: models, services/api/errors and services/api/timestamps.',
            },
          ],
        },
      ],
    },
  },
  {
    // Tests read Web Storage and cookies only to prove they stay empty.
    files: ['src/test/**'],
    rules: { 'no-restricted-properties': 'off', 'no-restricted-globals': 'off' },
  },
  {
    files: ['scripts/**/*.mjs', 'vite.config.ts', 'eslint.config.js'],
    languageOptions: { globals: globals.node },
  },
);
