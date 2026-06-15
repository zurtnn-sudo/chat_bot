import React, { useEffect, useRef, useState } from "react";
// Import highlight.js CORE + only the languages we teach, so the bundle stays
// small and offline. Highlighting runs once per code block (in the effect),
// not on every streaming token, to keep rendering fast.
import hljs from "highlight.js/lib/core";
import python from "highlight.js/lib/languages/python";
import javascript from "highlight.js/lib/languages/javascript";
import typescript from "highlight.js/lib/languages/typescript";
import sql from "highlight.js/lib/languages/sql";
import json from "highlight.js/lib/languages/json";
import bash from "highlight.js/lib/languages/bash";
import xml from "highlight.js/lib/languages/xml";
import css from "highlight.js/lib/languages/css";
import java from "highlight.js/lib/languages/java";
import cpp from "highlight.js/lib/languages/cpp";

[["python", python], ["javascript", javascript], ["typescript", typescript], ["sql", sql],
 ["json", json], ["bash", bash], ["xml", xml], ["css", css], ["java", java], ["cpp", cpp]]
  .forEach(([name, lang]) => { try { hljs.registerLanguage(name, lang); } catch (_) {} });

const ALIAS = { js: "javascript", ts: "typescript", py: "python", html: "xml",
                shell: "bash", sh: "bash", "c++": "cpp", c: "cpp", node: "javascript" };

// Renders a syntax-highlighted code block with a copy-to-clipboard button.
export default function CodeBlock({ code, language }) {
  const ref = useRef(null);
  const [copied, setCopied] = useState(false);
  const raw = (language || "").toLowerCase().trim();
  const lang = ALIAS[raw] || raw;

  // Highlight on mount / when code or language changes; use the named language if
  // known, else auto-detect, and fall back to plain text if hljs throws.
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    try {
      el.innerHTML = (lang && hljs.getLanguage(lang))
        ? hljs.highlight(code, { language: lang, ignoreIllegals: true }).value
        : hljs.highlightAuto(code).value;
    } catch (_) {
      el.textContent = code;
    }
  }, [code, lang]);

  // Copy the raw code and flash a "Copied ✓" confirmation for ~1.2s.
  function copy() {
    if (navigator.clipboard) {
      navigator.clipboard.writeText(code)
        .then(() => { setCopied(true); setTimeout(() => setCopied(false), 1200); })
        .catch(() => {});
    }
  }

  return (
    <div className="code-block">
      <div className="code-head">
        <span className="code-lang">{language || "code"}</span>
        <button type="button" className="code-copy" onClick={copy}>{copied ? "Copied ✓" : "Copy"}</button>
      </div>
      <pre className="code-pre"><code ref={ref} className="hljs" /></pre>
    </div>
  );
}
