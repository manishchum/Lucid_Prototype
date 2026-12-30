import { NextResponse } from "next/server";
import { buildAssetLinksPayload } from "@/lib/assetlinks";

// Android App Links verification for the LucidX mobile app. Served on every tenant host,
// so share links (https://<tenant>/content-library/share/<token>) can open the app directly.
// Set ANDROID_APP_SHA256_FINGERPRINTS (comma separated) to override or add signing-certificate
// fingerprint(s) (e.g. upload/release key alongside Play App Signing). Falls back to the
// Play App Signing SHA-256 fingerprint so verification succeeds out of the box.
export const dynamic = "force-dynamic";

export function GET() {
  return NextResponse.json(buildAssetLinksPayload(), {
    headers: {
      "Content-Type": "application/json",
      "Cache-Control": "public, max-age=3600",
    },
  });
}
