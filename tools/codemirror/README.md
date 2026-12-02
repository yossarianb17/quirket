# CodeMirror bundle for the app

`src/quirket/viewer/static/codemirror.js` is CodeMirror 6 (MIT, Marijn Haverbeke and
others) with Python highlighting and the One Dark theme, bundled into one file so the app
needs no network. `entry.js` exposes `window.QuirketCM` (`create`, `get`, `gotoLine`).

Rebuild (Node 18+):

    cd tools/codemirror
    npm ci
    npm run build

Versions are pinned in `package.json` and `package-lock.json`. The first line of the built
file carries the license notice; add it back after a rebuild.
