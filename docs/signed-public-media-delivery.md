# Signed public media delivery

The application keeps uploaded media private by default. Instagram Graph API image publishing
requires a publicly reachable HTTPS URL, so the optional signed route is disabled unless
both settings below are supplied:

- `MRH_PUBLIC_MEDIA_BASE_URL`: externally reachable HTTPS origin, for example
  `https://media.example.org`. Use a canonical lowercase DNS hostname with no explicit port
  or path prefix; DANIK v2 requires that exact host and route shape. Do not use a loopback,
  LAN-only, or development hostname.
- `MRH_PUBLIC_MEDIA_SIGNING_KEY`: random secret of at least 32 characters. Keep it out of
  source control and logs; rotate it if exposed.

The route `GET /public/media/{asset_id}?expires=...&signature=...` serves approved JPEG/PNG
images and MP4 video assets stored in the media metadata table. Its HMAC binds the UUID and expiry, expiry is
limited to 15 minutes, comparisons are constant-time, and the URL never accepts a path or
owner identifier. It does not expose the authenticated media management endpoints.

The origin must be configured at the public reverse proxy/CDN and verified from outside the
deployment network. Merely setting an HTTPS URL does not prove reachability. Apply request
rate limits at the edge and avoid logging query strings because they contain short-lived
bearer signatures.

The pull-driven dispatcher generates short-lived signed URLs for approved assets when processing
Instagram schedules. The DANIK Telegram adapter also uses this route for media contract v2:
it passes only an approved asset UUID and media metadata, then signs the URL immediately before
enqueueing. DANIK validates the exact configured hostname and downloads the media without
following redirects. The HMAC signing key remains in KHERADVAR and is never shared with DANIK.

The API still does not prove that the configured origin is reachable from Meta or DANIK; verify
that externally, then run controlled end-to-end acceptance tests before enabling production
schedules. Configure DANIK's non-secret `KHERADVAR_PUBLIC_MEDIA_HOST` to the same hostname as
`MRH_PUBLIC_MEDIA_BASE_URL`.
