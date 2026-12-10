import english from "../locales/en.json";

type MessageKey = keyof typeof english.messages;
export type Translate = (
  key: MessageKey | `language.${string}`,
  variables?: Record<string, string | number>,
) => string;

type Catalog = {
  locale: string;
  name: string;
  direction: "ltr" | "rtl";
  messages: Record<string, string>;
};

function isCatalog(value: unknown): value is Catalog {
  if (!value || typeof value !== "object"
    || !("locale" in value) || typeof value.locale !== "string"
    || !("name" in value) || typeof value.name !== "string" || !value.name.trim()
    || !("direction" in value) || (value.direction !== "ltr" && value.direction !== "rtl")
    || !("messages" in value) || !value.messages || typeof value.messages !== "object"
    || Array.isArray(value.messages)) return false;
  try {
    return Intl.getCanonicalLocales(value.locale)[0] === value.locale
      && Object.values(value.messages).every((message) => typeof message === "string" && message.trim());
  } catch {
    return false;
  }
}

export function validCatalogs(resources: unknown[]) {
  const catalogs = new Map<string, Catalog>([["en", { ...english, direction: "ltr" }]]);
  for (const resource of resources) {
    if (isCatalog(resource)) catalogs.set(resource.locale, resource);
  }
  return Array.from(catalogs.values()).sort((a, b) => a.locale.localeCompare(b.locale, "en"));
}

export function localeFor(catalogs: Catalog[], locale: string) {
  const active = catalogs.find((catalog) => catalog.locale === locale)
    ?? catalogs.find((catalog) => catalog.locale === "en")!;
  const fallback: Record<string, string> = english.messages;
  const runtimeEnglish = catalogs.find((catalog) => catalog.locale === "en")?.messages ?? fallback;
  const translate: Translate = (key, variables = {}) => {
    const message = [active.messages, runtimeEnglish, fallback]
      .find((messages) => Object.hasOwn(messages, key))?.[key] ?? key.replace(/^language\./, "");
    return message.replace(/\{(\w+)\}/g, (token, variable: string) => String(variables[variable] ?? token));
  };
  return { tag: active.locale, direction: active.direction, translate };
}

export function describeError(error: unknown, translate: Translate) {
  if (typeof error === "object" && error !== null && "code" in error && typeof error.code === "string") {
    const key = Object.hasOwn(english.messages, error.code) ? error.code as MessageKey : "engineFailed";
    const detail = "detail" in error && typeof error.detail === "string" ? error.detail : "";
    return { title: translate(key), detail };
  }
  return { title: translate("engineFailed"), detail: error instanceof Error ? error.message : String(error) };
}
