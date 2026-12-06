import { FormEvent, ReactNode, useEffect, useState } from "react";

import { pricingAuthApi } from "../lib/api";

type PricingAccessGateProps = {
  children: ReactNode;
  title?: string;
  description?: string;
  buttonLabel?: string;
};

export function PricingAccessGate({
  children,
  title = "Pricing Intelligence",
  description = "This page contains sensitive pricing information. Enter the access password to continue.",
  buttonLabel = "Enter Pricing",
}: PricingAccessGateProps) {
  const [status, setStatus] = useState<"checking" | "locked" | "open">("checking");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    pricingAuthApi.status()
      .then(({ authenticated }) => setStatus(authenticated ? "open" : "locked"))
      .catch(() => setStatus("locked"));
  }, []);

  async function unlock(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setError("");
    try {
      await pricingAuthApi.login(password);
      setStatus("open");
    } catch {
      setError("Incorrect password. Please try again.");
    } finally {
      setSubmitting(false);
    }
  }

  if (status === "open") return <>{children}</>;

  return <div className="pricing-gate-wrap">
    <section className="pricing-gate" aria-busy={status === "checking"}>
      <div className="pricing-gate-icon" aria-hidden="true">{status === "checking" ? "…" : <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round"><rect x="5" y="11" width="14" height="10" rx="2" /><path d="M8 11V7a4 4 0 0 1 8 0v4" /></svg>}</div>
      <p className="pricing-gate-kicker">RESTRICTED ACCESS</p>
      <h1>{title}</h1>
      {status === "checking" ? <p>Checking access…</p> : <>
        <p>{description}</p>
        <form onSubmit={unlock}>
          <label htmlFor="pricing-password">Access password</label>
          <input
            id="pricing-password"
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            autoComplete="current-password"
            autoFocus
            required
          />
          {error && <div className="pricing-gate-error" role="alert">{error}</div>}
          <button type="submit" disabled={submitting}>{submitting ? "Verifying…" : buttonLabel}</button>
        </form>
      </>}
    </section>
  </div>;
}
