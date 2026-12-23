"use client";
import Script from "next/script";
export default function Home(){
 return <><div id="db-root"/><Script src="/market.js?v=enterprise-v13" strategy="afterInteractive"/></>;
}
