/**
 * GEVAX Integration Brand Badges and Symbols
 * Original, crisp vector badges styled with authentic brand colors and geometry.
 */

export const BRAND_COLORS = {
  slack: "#4A154B",
  github: "#24292F",
  "google.sheets": "#0F9D58",
  "google.calendar": "#4285F4",
  gmail: "#EA4335",
  "google.drive": "#FFBA00",
  discord: "#5865F2",
  notion: "#191919",
  telegram: "#24A1DE",
  microsoft365: "#00A4EF",
  jira: "#0052CC",
  workspace: "#7C3AED",
};

export function getLogo(providerKey, size = 24) {
  const key = (providerKey || "").toLowerCase();

  if (key.includes("slack")) {
    return `<svg width="${size}" height="${size}" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg" aria-label="Slack">
      <rect width="32" height="32" rx="8" fill="#1A1D21"/>
      <circle cx="10" cy="12" r="3" fill="#36C5F0"/>
      <rect x="8" y="14" width="4" height="8" rx="2" fill="#2EB67D"/>
      <circle cx="22" cy="20" r="3" fill="#ECB22E"/>
      <rect x="20" y="10" width="4" height="8" rx="2" fill="#E01E5A"/>
      <rect x="12" y="10" width="8" height="4" rx="2" fill="#36C5F0"/>
      <rect x="12" y="18" width="8" height="4" rx="2" fill="#ECB22E"/>
    </svg>`;
  }

  if (key.includes("github")) {
    return `<svg width="${size}" height="${size}" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg" aria-label="GitHub">
      <rect width="32" height="32" rx="8" fill="#161B22"/>
      <path d="M16 6a10 10 0 0 0-3.16 19.49c.5.1.68-.22.68-.48v-1.7c-2.78.6-3.37-1.34-3.37-1.34-.46-1.16-1.11-1.47-1.11-1.47-.91-.62.07-.61.07-.61 1 .07 1.53 1.03 1.53 1.03.89 1.53 2.34 1.09 2.91.83.09-.65.35-1.09.64-1.34-2.22-.25-4.55-1.11-4.55-4.94 0-1.09.39-1.98 1.03-2.68-.1-.25-.45-1.27.1-2.64 0 0 .84-.27 2.75 1.02a9.58 9.58 0 0 1 5 0c1.91-1.3 2.75-1.02 2.75-1.02.55 1.37.2 2.39.1 2.64.64.7 1.03 1.59 1.03 2.68 0 3.84-2.34 4.68-4.57 4.93.36.31.68.92.68 1.85v2.75c0 .27.18.59.69.48A10 10 0 0 0 16 6z" fill="#F0F6FC"/>
    </svg>`;
  }

  if (key.includes("sheet")) {
    return `<svg width="${size}" height="${size}" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg" aria-label="Google Sheets">
      <rect width="32" height="32" rx="8" fill="#0F9D58"/>
      <rect x="8" y="7" width="16" height="18" rx="2" fill="#FFFFFF"/>
      <path d="M12 12h8v8h-8v-8zm0 3h8m-8 3h8m-5-6v8" stroke="#0F9D58" stroke-width="1.2"/>
    </svg>`;
  }

  if (key.includes("calendar")) {
    return `<svg width="${size}" height="${size}" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg" aria-label="Google Calendar">
      <rect width="32" height="32" rx="8" fill="#1A1D21"/>
      <rect x="7" y="8" width="18" height="17" rx="3" fill="#FFFFFF"/>
      <rect x="7" y="8" width="18" height="5" rx="2" fill="#4285F4"/>
      <text x="16" y="21" font-family="sans-serif" font-size="9" font-weight="bold" fill="#4285F4" text-anchor="middle">31</text>
    </svg>`;
  }

  if (key.includes("gmail") || key.includes("mail")) {
    return `<svg width="${size}" height="${size}" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg" aria-label="Gmail">
      <rect width="32" height="32" rx="8" fill="#1A1D21"/>
      <rect x="7" y="9" width="18" height="14" rx="2" fill="#FFFFFF"/>
      <path d="M7 10l9 7 9-7" stroke="#EA4335" stroke-width="2" stroke-linecap="round"/>
      <path d="M7 10v13m18-13v13" stroke="#4285F4" stroke-width="2"/>
    </svg>`;
  }

  if (key.includes("drive")) {
    return `<svg width="${size}" height="${size}" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg" aria-label="Google Drive">
      <rect width="32" height="32" rx="8" fill="#1A1D21"/>
      <path d="M12 9h8l5 9h-8l-5-9z" fill="#FFBA00"/>
      <path d="M7 23l5-9 4 7h-9z" fill="#0F9D58"/>
      <path d="M16 23h9l-4-7h-8l3 7z" fill="#4285F4"/>
    </svg>`;
  }

  if (key.includes("discord")) {
    return `<svg width="${size}" height="${size}" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg" aria-label="Discord">
      <rect width="32" height="32" rx="8" fill="#5865F2"/>
      <path d="M22 11a14 14 0 0 0-4-1.2l-.5 1a12 12 0 0 0-3 0l-.5-1A14 14 0 0 0 10 11a15 15 0 0 0-2 10 14 14 0 0 0 5 2.5l1-1.5a9 9 0 0 1-2-.9l.5-.4c3.5 1.6 7.5 1.6 11 0l.5.4a9 9 0 0 1-2 .9l1 1.5a14 14 0 0 0 5-2.5 15 15 0 0 0-2-10zM13 18a1.8 1.8 0 1 1 0-3.6 1.8 1.8 0 0 1 0 3.6zm6 0a1.8 1.8 0 1 1 0-3.6 1.8 1.8 0 0 1 0 3.6z" fill="#FFFFFF"/>
    </svg>`;
  }

  if (key.includes("notion")) {
    return `<svg width="${size}" height="${size}" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg" aria-label="Notion">
      <rect width="32" height="32" rx="8" fill="#191919"/>
      <rect x="7" y="7" width="18" height="18" rx="3" stroke="#F4F4F6" stroke-width="1.5"/>
      <path d="M11 11v10l7-10v10" stroke="#F4F4F6" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
    </svg>`;
  }

  if (key.includes("telegram")) {
    return `<svg width="${size}" height="${size}" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg" aria-label="Telegram">
      <rect width="32" height="32" rx="8" fill="#24A1DE"/>
      <path d="M23 10L9 15.5c-1 .4-1 1 0 1.3l3.5 1.1 8-5c.4-.3.8-.1.5.2l-6.5 6-.2 3.5c.4 0 .5-.2.7-.4l1.8-1.7 3.7 2.7c.7.4 1.2.2 1.4-.6l2.5-11.5c.2-1-.3-1.4-1.4-1.1z" fill="#FFFFFF"/>
    </svg>`;
  }

  if (key.includes("jira")) {
    return `<svg width="${size}" height="${size}" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg" aria-label="Jira">
      <rect width="32" height="32" rx="8" fill="#0052CC"/>
      <path d="M16 8l5 5-5 5-5-5 5-5z" fill="#2684FF"/>
      <path d="M16 14l5 5-5 5-5-5 5-5z" fill="#FFFFFF"/>
    </svg>`;
  }

  if (key.includes("microsoft") || key.includes("m365")) {
    return `<svg width="${size}" height="${size}" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg" aria-label="Microsoft 365">
      <rect width="32" height="32" rx="8" fill="#1A1D21"/>
      <rect x="9" y="9" width="6" height="6" fill="#F25022"/>
      <rect x="17" y="9" width="6" height="6" fill="#7FBA00"/>
      <rect x="9" y="17" width="6" height="6" fill="#00A4EF"/>
      <rect x="17" y="17" width="6" height="6" fill="#FFB900"/>
    </svg>`;
  }

  if (key.includes("workspace") || key.includes("task")) {
    return `<svg width="${size}" height="${size}" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg" aria-label="Workspace Tasks">
      <rect width="32" height="32" rx="8" fill="#7C3AED" fill-opacity="0.2"/>
      <rect x="7" y="7" width="18" height="18" rx="4" stroke="#8B5CF6" stroke-width="1.5"/>
      <path d="M12 16l3 3 5-6" stroke="#A78BFA" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
    </svg>`;
  }

  return `<svg width="${size}" height="${size}" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg" aria-label="GEVAX">
    <defs>
      <linearGradient id="gevax-top" x1="16" y1="4" x2="16" y2="16" gradientUnits="userSpaceOnUse">
        <stop offset="0%" stop-color="#EA4335"/>
        <stop offset="100%" stop-color="#A855F7"/>
      </linearGradient>
      <linearGradient id="gevax-right" x1="28" y1="16" x2="16" y2="16" gradientUnits="userSpaceOnUse">
        <stop offset="0%" stop-color="#4285F4"/>
        <stop offset="100%" stop-color="#6366F1"/>
      </linearGradient>
      <linearGradient id="gevax-bottom" x1="16" y1="28" x2="16" y2="16" gradientUnits="userSpaceOnUse">
        <stop offset="0%" stop-color="#34A853"/>
        <stop offset="100%" stop-color="#06B6D4"/>
      </linearGradient>
      <linearGradient id="gevax-left" x1="4" y1="16" x2="16" y2="16" gradientUnits="userSpaceOnUse">
        <stop offset="0%" stop-color="#FBBC05"/>
        <stop offset="100%" stop-color="#F97316"/>
      </linearGradient>
    </defs>
    <rect x="0.5" y="0.5" width="31" height="31" rx="8.5" fill="rgba(14,14,22,0.9)" stroke="rgba(255,255,255,0.14)"/>
    <path d="M16 4.5C16.8 11.2 20.8 15.2 27.5 16C20.8 16.8 16.8 20.8 16 27.5C15.2 20.8 11.2 16.8 4.5 16C11.2 15.2 15.2 11.2 16 4.5Z" fill="url(#gevax-right)"/>
    <path d="M16 4.5C16.8 11.2 20.8 15.2 27.5 16H16V4.5Z" fill="url(#gevax-top)" opacity="0.9"/>
    <path d="M16 27.5C15.2 20.8 11.2 16.8 4.5 16H16V27.5Z" fill="url(#gevax-bottom)" opacity="0.9"/>
    <path d="M4.5 16C11.2 15.2 15.2 11.2 16 4.5V16H4.5Z" fill="url(#gevax-left)" opacity="0.92"/>
  </svg>`;
}
