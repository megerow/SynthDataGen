# Vendored third-party files

The web app serves every file itself (its security policy blocks anything from the internet), so the one
third-party front-end dependency is copied into the repository instead of loaded from a CDN.

| File | What | Version | Licence | SHA-256 |
|---|---|---|---|---|
| `src/synthgen/ui/static/bootstrap.min.css` | Bootstrap CSS (no JavaScript is used) | 5.3.9 | MIT (`bootstrap.LICENSE.txt`) | `9caac977a0af0c2229abd397eee3345899c4020da2a1a0b711c1cc543fe3719d` |

Source: the official npm package `bootstrap@5.3.9`, whose SHA-512 was checked against the value the npm registry
publishes before the file was copied out. The file is unmodified; the app's own look is in `app.css`.
`tests/test_ui_static.py` fails if the file's hash changes or it starts referencing anything remote.

## Updating Bootstrap

1. `npm view bootstrap version` to find the release; download `https://registry.npmjs.org/bootstrap/-/bootstrap-<version>.tgz`
   into an empty folder and compare its SHA-512 with `npm view bootstrap@<version> dist.integrity`.
2. Extract only `package/dist/css/bootstrap.min.css` and `package/LICENSE`; replace the two files here.
3. Update the version and SHA-256 in this table and in `tests/test_ui_static.py`; click through every screen in
   light and dark mode (class names and variables can change between releases).
4. Review the release notes for security fixes; Bootstrap's CSS has had none that affect a page like this, but
   the licence and provenance check is the point.
