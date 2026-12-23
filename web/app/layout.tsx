import type { Metadata } from "next";
import type { ReactNode } from "react";
import Script from "next/script";
export const metadata: Metadata={title:"DealBasket | Shop your neighbourhood",description:"Full-catalog multi-store retail marketplace",manifest:"/manifest.json"};
export default function RootLayout({children}:{children:ReactNode}) {
  return <html lang="en"><head><link rel="stylesheet" href="/style.css?v=enterprise-v13"/></head><body><Script id="backend-config" strategy="beforeInteractive">{`window.DEALBASKET_API=${JSON.stringify(process.env.NEXT_PUBLIC_API_URL||"http://127.0.0.1:8011")};`}</Script>{children}</body></html>;
}
