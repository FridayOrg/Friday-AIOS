"use client";

import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Settings, User, Plug } from "lucide-react";
import ProfileDetails from "@/components/ProfileDetails";
import IntegrationsPanel from "@/components/IntegrationsPanel";

const SECTIONS = [
  { slug: "profile", title: "Profile", icon: User },
  { slug: "integrations", title: "Integrations", icon: Plug },
] as const;

type SectionSlug = (typeof SECTIONS)[number]["slug"];

export default function SettingsPage() {
  return <Suspense><SettingsContent /></Suspense>;
}

function SettingsContent() {
  const query = useSearchParams();
  const [activeSlug, setActiveSlug] = useState<SectionSlug>(query.get("tab") === "integrations" ? "integrations" : "profile");

  return (
    <div className="p-4 md:p-8 max-w-5xl mx-auto min-h-full bg-[#F5F6F8]">
      <div className="flex items-center gap-2 mb-6">
        <Settings size={22} className="text-sky-600" />
        <h1 className="text-2xl font-bold text-slate-900">Settings</h1>
      </div>

      <div className="flex flex-col sm:flex-row gap-6">
        <nav className="sm:w-40 shrink-0 flex sm:flex-col gap-1">
          {SECTIONS.map(({ slug, title, icon: Icon }) => (
            <button
              key={slug}
              onClick={() => setActiveSlug(slug)}
              className={`flex items-center gap-2 text-left text-sm rounded-lg px-3 py-2 font-medium transition-colors ${
                slug === activeSlug ? "bg-sky-50 text-sky-700" : "text-slate-600 hover:bg-gray-100"
              }`}
            >
              <Icon size={15} />
              {title}
            </button>
          ))}
        </nav>

        <div className="flex-1 min-w-0">
          {activeSlug === "profile" ? (
            <ProfileDetails />
          ) : (
            <div className="bg-white rounded-2xl border border-gray-200 shadow-sm p-4 md:p-8">
              <IntegrationsPanel />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
