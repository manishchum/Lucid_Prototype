import { NextResponse } from "next/server";

// Android App Links verification for the LucidX mobile app. Served on every tenant host,
// so share links (https://<tenant>/content-library/share/<token>) can open the app directly.
// Set ANDROID_APP_SHA256_FINGERPRINTS (comma separated) to the SHA-256 signing-certificate
// fingerprint(s): the Play App Signing key from Play Console, plus the upload/release key
// if you distribute builds outside Play. Unset => 404 (links just open in the browser).
export const dynamic = "force-dynamic";

const PACKAGE_NAME = process.env.ANDROID_APP_PACKAGE || "com.workfloww.lucidmobile";

export function GET() {
  const fingerprints = (process.env.ANDROID_APP_SHA256_FINGERPRINTS || "")
    .split(",")
    .map((f) => f.trim().toUpperCase())
    .filter((f) => /^([0-9A-F]{2}:){31}[0-9A-F]{2}$/.test(f));

  if (fingerprints.length === 0) {
    return new NextResponse("Not found", { status: 404 });
  }

  return NextResponse.json(
    [
      {
        relation: ["delegate_permission/common.handle_all_urls"],
        target: {
          namespace: "android_app",
          package_name: PACKAGE_NAME,
          sha256_cert_fingerprints: fingerprints,
        },
      },
    ],
    { headers: { "Cache-Control": "public, max-age=3600" } }
  );
}
