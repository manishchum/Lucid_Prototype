/** The company logo. Falls back to a generic Lucid tile when the company has no logo. */
export function BrandMark({ logoUrl, name }: { logoUrl?: string | null; name: string }) {
  if (logoUrl) {
    return <img src={logoUrl} alt={`${name} logo`} className="w-10 h-10 object-contain shrink-0  bg-white p-1 " />;
  }
  return (
    <div className="w-10 h-10 bg-lucid-soft flex items-center justify-center shrink-0">
      <svg className="w-5 h-5 text-lucid" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden>
        <rect x="6" y="4" width="3" height="14" fill="currentColor" rx="0.5" />
        <rect x="6" y="15" width="9" height="3" fill="currentColor" rx="0.5" />
      </svg>
    </div>
  );
}
