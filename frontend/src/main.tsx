// Standalone shell for testing. On the main site, import { LeadsApp } from "./leads/LeadsApp" into an admin route instead.
import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { configureLeadsApi } from "./leads/api";
import { LeadsApp } from "./leads/LeadsApp";

const KEY = "leads_token";

function readToken(): string | null {
  try {
    return sessionStorage.getItem(KEY);
  } catch {
    return null;
  }
}

function Login({ onDone, message }: { onDone: () => void; message: string | null }) {
  const [token, setToken] = useState("");
  return (
    <form
      className="ld-login"
      onSubmit={(e) => {
        e.preventDefault();
        try { sessionStorage.setItem(KEY, token.trim()); } catch { /* storage blocked */ }
        onDone();
      }}
    >
      <h1>KJS Leads</h1>
      <p>Enter the access token you were given (LEADS_ADMIN_TOKEN on the server).</p>
      {message && <div className="ld-error" role="alert">{message}</div>}
      <input type="password" value={token} onChange={(e) => setToken(e.target.value)} autoFocus required aria-label="Admin token"
        autoComplete="current-password" spellCheck={false} />
      <button type="submit">Open</button>
    </form>
  );
}

function Root() {
  const [signedIn, setSignedIn] = useState(() => !!readToken());
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    // Wrong or old token: forget it and show the login screen again.
    configureLeadsApi({
      onUnauthorized: (sent) => {
        const now = readToken();
        if (now && sent.Authorization !== `Bearer ${now}`) return; // answer to an older login: ignore
        try { sessionStorage.removeItem(KEY); } catch { /* storage blocked */ }
        setMessage("That token was not accepted. Check it was copied exactly, with no extra spaces.");
        setSignedIn(false);
      },
    });
  }, []);

  if (!signedIn) return <Login message={message} onDone={() => { setMessage(null); setSignedIn(true); }} />;
  return (
    <>
      <LeadsApp />
      <button
        className="ld-signout"
        onClick={() => {
          try { sessionStorage.removeItem(KEY); } catch { /* storage blocked */ }
          setSignedIn(false);
        }}
      >
        Sign out
      </button>
    </>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><Root /></StrictMode>);
