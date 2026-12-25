"use client";

import * as React from "react";
import { EyeOff } from "lucide-react";
import { useAuth } from "@/components/auth/auth-provider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { AlertBanner, Spinner } from "@/components/ui/states";
import { api, ApiError } from "@/lib/api";

export function BlindDiscoveryPrivacyCard() {
  const { user } = useAuth();
  const canManage = user?.role === "ORG_ADMIN" || user?.role === "NETWORK_ADMIN";

  const [loaded, setLoaded] = React.useState(false);
  const [enabled, setEnabled] = React.useState(false);
  const [allowExact, setAllowExact] = React.useState(true);
  const [allowPotential, setAllowPotential] = React.useState(false);
  const [minOrderQty, setMinOrderQty] = React.useState("1");
  const [categoriesText, setCategoriesText] = React.useState("");

  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [success, setSuccess] = React.useState<string | null>(null);

  React.useEffect(() => {
    let active = true;
    async function load() {
      try {
        const res = await api.blindDiscovery.getPreferences();
        if (!active) return;
        setEnabled(res.blind_discovery_enabled);
        setAllowExact(res.blind_allow_exact_match);
        setAllowPotential(res.blind_allow_potential_match);
        setMinOrderQty(String(res.blind_min_order_quantity));
        setCategoriesText(res.blind_permitted_categories.join(", "));
        setLoaded(true);
      } catch {
        // Non-blocking if user belongs to admin org or endpoint unavailable
      }
    }
    if (user && user.organization?.org_type !== "ADMIN") {
      void load();
    }
    return () => {
      active = false;
    };
  }, [user]);

  if (!loaded || user?.organization?.org_type === "ADMIN") {
    return null;
  }

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSuccess(null);

    const parsedQty = Number.parseInt(minOrderQty, 10);
    if (Number.isNaN(parsedQty) || parsedQty < 1) {
      setError("Minimum order quantity must be at least 1.");
      return;
    }
    if (enabled && !allowExact && !allowPotential) {
      setError(
        "Enable at least one request type (exact-match or potential-match) when participating in blind discovery."
      );
      return;
    }

    setSaving(true);
    try {
      const updated = await api.blindDiscovery.updatePreferences({
        blind_discovery_enabled: enabled,
        blind_allow_exact_match: allowExact,
        blind_allow_potential_match: allowPotential,
        blind_min_order_quantity: parsedQty,
        blind_permitted_categories: categoriesText
          .split(",")
          .map((c) => c.trim())
          .filter(Boolean),
      });
      setEnabled(updated.blind_discovery_enabled);
      setAllowExact(updated.blind_allow_exact_match);
      setAllowPotential(updated.blind_allow_potential_match);
      setMinOrderQty(String(updated.blind_min_order_quantity));
      setCategoriesText(updated.blind_permitted_categories.join(", "));
      setSuccess("Blind Inventory Discovery privacy preferences saved.");
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Unable to update blind discovery preferences."
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <EyeOff className="h-4 w-4 text-blue-700" />
            <CardTitle className="text-base">
              Blind Inventory Discovery Privacy Preferences
            </CardTitle>
          </div>
          <Badge variant={enabled ? "success" : "secondary"}>
            {enabled ? "Opted In" : "Disabled"}
          </Badge>
        </div>
        <CardDescription>
          Control whether your organization participates in anonymous blind discovery and which
          request types, minimum order quantities, and part categories are permitted.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={handleSave} className="space-y-4">
          {error ? <AlertBanner variant="error">{error}</AlertBanner> : null}
          {success ? <AlertBanner variant="success">{success}</AlertBanner> : null}

          <div className="grid sm:grid-cols-3 gap-3 rounded-md border border-slate-200 bg-slate-50 p-3 text-xs">
            <label className="inline-flex items-center gap-2 cursor-pointer font-medium text-slate-900">
              <input
                type="checkbox"
                checked={enabled}
                disabled={!canManage}
                onChange={(e) => setEnabled(e.target.checked)}
              />
              Enable blind discovery
            </label>
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={allowExact}
                disabled={!canManage}
                onChange={(e) => setAllowExact(e.target.checked)}
              />
              Allow exact-match requests
            </label>
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={allowPotential}
                disabled={!canManage}
                onChange={(e) => setAllowPotential(e.target.checked)}
              />
              Allow potential-match requests
            </label>
          </div>

          <div className="grid sm:grid-cols-2 gap-3">
            <FormField
              id="blind-min-qty"
              label="Minimum Order Quantity"
              required
              hint="Requests below this quantity will not match your organization."
            >
              <Input
                id="blind-min-qty"
                type="number"
                min={1}
                step={1}
                value={minOrderQty}
                disabled={!canManage}
                onChange={(e) => setMinOrderQty(e.target.value)}
              />
            </FormField>

            <FormField
              id="blind-categories"
              label="Permitted Part Categories (comma-separated)"
              hint="Leave blank to allow all categories when opted in."
            >
              <Input
                id="blind-categories"
                value={categoriesText}
                disabled={!canManage}
                onChange={(e) => setCategoriesText(e.target.value)}
                placeholder="Bearings, Seals, Motors"
              />
            </FormField>
          </div>

          {!canManage ? (
            <p className="text-xs text-slate-500">
              Only organization administrators can modify blind discovery privacy settings.
            </p>
          ) : (
            <div className="flex justify-end">
              <Button type="submit" disabled={saving}>
                {saving ? <Spinner className="h-4 w-4 mr-2 text-white" /> : null}
                Save Privacy Preferences
              </Button>
            </div>
          )}
        </form>
      </CardContent>
    </Card>
  );
}
