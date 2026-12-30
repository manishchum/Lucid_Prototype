const DEFAULT_PACKAGE_NAME = "com.workfloww.lucidmobile";
export const DEFAULT_SHA256_FINGERPRINTS = [
  "35:49:68:07:40:07:34:DC:57:A7:22:FC:17:85:98:AA:C2:DC:DD:92:2F:82:1F:3B:37:5C:C3:82:8B:21:3F:CC",
];

const SHA256_REGEX = /^([0-9A-F]{2}:){31}[0-9A-F]{2}$/;

export function parseFingerprints(raw: string | undefined): string[] {
  const parsed = (raw || "")
    .split(",")
    .map((f) => f.trim().toUpperCase())
    .filter((f) => SHA256_REGEX.test(f));
  return Array.from(new Set(parsed));
}

export function buildAssetLinksPayload(
  packageName = process.env.ANDROID_APP_PACKAGE || DEFAULT_PACKAGE_NAME,
  rawFingerprints = process.env.ANDROID_APP_SHA256_FINGERPRINTS
) {
  const envFingerprints = parseFingerprints(rawFingerprints);
  const fingerprints =
    envFingerprints.length > 0 ? envFingerprints : DEFAULT_SHA256_FINGERPRINTS;

  return [
    {
      relation: ["delegate_permission/common.handle_all_urls"],
      target: {
        namespace: "android_app",
        package_name: packageName,
        sha256_cert_fingerprints: fingerprints,
      },
    },
  ];
}
