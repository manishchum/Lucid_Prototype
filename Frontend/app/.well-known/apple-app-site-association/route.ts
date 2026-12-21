import { NextResponse } from "next/server";

// iOS Universal Links association for the LucidX mobile app. Served on every tenant host.
// Set APPLE_TEAM_ID (10-character Apple Developer Team ID). Unset => 404 (links open in Safari).
export const dynamic = "force-dynamic";

const BUNDLE_ID = process.env.IOS_APP_BUNDLE_ID || "com.workfloww.lucidmobile";

export function GET() {
  const teamId = (process.env.APPLE_TEAM_ID || "").trim().toUpperCase();
  if (!/^[A-Z0-9]{10}$/.test(teamId)) {
    return new NextResponse("Not found", { status: 404 });
  }

  return NextResponse.json(
    {
      applinks: {
        details: [
          {
            appIDs: [`${teamId}.${BUNDLE_ID}`],
            components: [{ "/": "/content-library/share/*" }],
          },
        ],
      },
    },
    { headers: { "Cache-Control": "public, max-age=3600" } }
  );
}
