Extra CA certificates for the image build (none by default).

If your network re-signs HTTPS traffic, the build fails with
"CERTIFICATE_VERIFY_FAILED: self-signed certificate in certificate chain".
Export your network's root (and intermediate) certificates as PEM .crt files into a folder
OUTSIDE this repository and build with:

    docker build --build-context certs=C:\path\to\certs ...
    scripts\release.ps1 -Version 1.0.0 -CertsDir C:\path\to\certs

Only public certificates go here, never private keys.
