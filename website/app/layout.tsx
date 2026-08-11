import type { Metadata } from "next";
import "./globals.css";
import { absoluteUrl, siteConfig } from "../lib/site";

export const metadata: Metadata = {
  metadataBase: new URL(siteConfig.url),
  title: {
    default: "CognitivTrust — Invisible Security for Modern Engineering Teams",
    template: "%s | CognitivTrust",
  },
  description:
    siteConfig.description,
  keywords: [
    "DevSecOps",
    "security",
    "threat modeling",
    "SAST",
    "DAST",
    "code security",
    "AI security",
    "SDLC security",
    "SOC2",
  ],
  icons: {
    icon: "/ct_logo_icon.svg",
    shortcut: "/ct_logo_icon.svg",
    apple: "/ct_logo_icon.svg",
  },
  alternates: {
    canonical: "/",
  },
  openGraph: {
    title: "CognitivTrust — Invisible Security for Modern Engineering Teams",
    description:
      siteConfig.shortDescription,
    type: "website",
    siteName: "CognitivTrust",
    url: siteConfig.url,
  },
  twitter: {
    card: "summary_large_image",
    title: "CognitivTrust — Invisible Security for Modern Engineering Teams",
    description:
      siteConfig.shortDescription,
  },
  robots: {
    index: true,
    follow: true,
  },
};

const organizationJsonLd = {
  "@context": "https://schema.org",
  "@type": "Organization",
  name: siteConfig.name,
  url: siteConfig.url,
  logo: absoluteUrl("/ct_logo_icon.svg"),
  description: siteConfig.description,
  email: siteConfig.email,
  sameAs: [siteConfig.githubUrl],
  contactPoint: [
    {
      "@type": "ContactPoint",
      contactType: "sales",
      email: siteConfig.email,
      availableLanguage: ["en"],
      url: absoluteUrl("/contact/"),
    },
  ],
};

const websiteJsonLd = {
  "@context": "https://schema.org",
  "@type": "WebSite",
  name: siteConfig.name,
  url: siteConfig.url,
  description: siteConfig.description,
  publisher: {
    "@type": "Organization",
    name: siteConfig.name,
    url: siteConfig.url,
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        <link
          rel="alternate"
          type="text/plain"
          title="LLMs summary"
          href={absoluteUrl("/llms.txt")}
        />
        <link
          rel="alternate"
          type="text/plain"
          title="LLMs full"
          href={absoluteUrl("/llms-full.txt")}
        />
        <link
          rel="alternate"
          type="application/json"
          title="Site entities"
          href={absoluteUrl("/site-entities.json")}
        />
        <link
          href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;600;700;800&family=Outfit:wght@300;400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap"
          rel="stylesheet"
        />
      </head>
      <body>
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(organizationJsonLd) }}
        />
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(websiteJsonLd) }}
        />
        {children}
      </body>
    </html>
  );
}
