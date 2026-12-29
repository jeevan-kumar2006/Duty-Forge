import React, { createContext, useContext, useState, useCallback, useMemo, useEffect } from 'react';
import en from './en.json';
import kn from './kn.json';

export type Lang = 'en' | 'kn';

type Dictionary = Record<string, Record<string, string>>;

const dicts: Record<Lang, Dictionary> = {
  en: en as Dictionary,
  kn: kn as Dictionary,
};

interface I18nContextValue {
  lang: Lang;
  setLang: (l: Lang) => void;
  toggleLang: () => void;
  t: (key: string, params?: Record<string, string | number>) => string;
}

const I18nContext = createContext<I18nContextValue | null>(null);

export const I18nProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [lang, setLangState] = useState<Lang>(() => {
    const saved = localStorage.getItem('df_lang');
    return saved === 'kn' || saved === 'en' ? saved : 'en';
  });

  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  const setLang = useCallback((l: Lang) => {
    setLangState(l);
    localStorage.setItem('df_lang', l);
  }, []);

  const toggleLang = useCallback(() => {
    setLang(lang === 'en' ? 'kn' : 'en');
  }, [lang, setLang]);

  const t = useCallback(
    (key: string, params?: Record<string, string | number>) => {
      const [ns, ...rest] = key.split('.');
      const field = rest.join('.');
      let val = dicts[lang]?.[ns]?.[field] ?? dicts.en?.[ns]?.[field] ?? key;
      if (params) {
        for (const [k, v] of Object.entries(params)) {
          val = val.replace(new RegExp(`\\{${k}\\}`, 'g'), String(v));
        }
      }
      return val;
    },
    [lang],
  );

  const value = useMemo(() => ({ lang, setLang, toggleLang, t }), [lang, setLang, toggleLang, t]);

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
};

export function useI18n(): I18nContextValue {
  const ctx = useContext(I18nContext);
  if (!ctx) throw new Error('useI18n must be used within I18nProvider');
  return ctx;
}
