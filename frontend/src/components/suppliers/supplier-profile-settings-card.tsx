"use client";

import * as React from "react";
import { Shield } from "lucide-react";
import { useAuth } from "@/components/auth/auth-provider";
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
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api";

export function SupplierProfileSettingsCard() {
  const { user } = useAuth();
  const canManage = user?.role === "ORG_ADMIN" || user?.role === "NETWORK_ADMIN";

  const [loaded, setLoaded] = React.useState(false);
  const [isDiscoverable, setIsDiscoverable] = React.useState(true);
  const [hideCoords, setHideCoords] = React.useState(false);
  const [showPublicContact, setShowPublicContact] = React.useState(false);
  const [description, setDescription] = React.useState("");
  const [categories, setCategories] = React.useState("");
  const [manufacturers, setManufacturers] = React.useState("");
  const [publicEmail, setPublicEmail] = React.useState("");
  const [publicPhone, setPublicPhone] = React.useState("");

  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [success, setSuccess] = React.useState<string | null>(null);

  React.useEffect(() => {
    let active = true;
    async function load() {
      try {
        const res = await api.suppliers.getMyProfile();
        if (!active) return;
        setIsDiscoverable(res.is_discoverable);
        setHideCoords(res.hide_exact_coordinates);
        setShowPublicContact(res.show_public_contact);
        setDescription(res.public_description ?? "");
        setCategories(res.supplier_categories.join(", "));
        setManufacturers(res.supported_manufacturers.join(", "));
        setPublicEmail(res.public_contact_email ?? "");
        setPublicPhone(res.public_contact_phone ?? "");
        setLoaded(true);
      } catch {
        // Non-blocking if backend endpoint unavailable for admin org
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
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      await api.suppliers.updateMyProfile({
        is_discoverable: isDiscoverable,
        hide_exact_coordinates: hideCoords,
        show_public_contact: showPublicContact,
        public_description: description.trim() || null,
        supplier_categories: categories
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        supported_manufacturers: manufacturers
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        public_contact_email: publicEmail.trim() || null,
        public_contact_phone: publicPhone.trim() || null,
      });
      setSuccess("Supplier discovery & privacy settings updated.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to update supplier settings.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2">
          <Shield className="h-4 w-4 text-blue-700" />
          <CardTitle className="text-base">Supplier Discovery & Location Privacy</CardTitle>
        </div>
        <CardDescription>
          Control public supplier directory visibility, coordinate masking, and supported spare-part categories.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={handleSave} className="space-y-4">
          {error ? <AlertBanner variant="error">{error}</AlertBanner> : null}
          {success ? <AlertBanner variant="success">{success}</AlertBanner> : null}

          <div className="grid sm:grid-cols-3 gap-3 rounded-md border border-slate-200 bg-slate-50 p-3 text-xs">
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={isDiscoverable}
                disabled={!canManage}
                onChange={(e) => setIsDiscoverable(e.target.checked)}
              />
              <span>Publicly discoverable</span>
            </label>
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={hideCoords}
                disabled={!canManage}
                onChange={(e) => setHideCoords(e.target.checked)}
              />
              <span>Mask exact coordinates</span>
            </label>
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={showPublicContact}
                disabled={!canManage}
                onChange={(e) => setShowPublicContact(e.target.checked)}
              />
              <span>Show public sales contact</span>
            </label>
          </div>

          <FormField id="sup-public-desc" label="Public Supplier Description">
            <Textarea
              id="sup-public-desc"
              rows={2}
              disabled={!canManage}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Capabilities, warehousing region, and dispatch lead times..."
            />
          </FormField>

          <div className="grid sm:grid-cols-2 gap-3">
            <FormField id="sup-cats" label="Categories (comma-separated)">
              <Input
                id="sup-cats"
                disabled={!canManage}
                value={categories}
                onChange={(e) => setCategories(e.target.value)}
                placeholder="Bearings, Seals, Industrial Motors"
              />
            </FormField>
            <FormField id="sup-mfgs" label="Declared Manufacturers (comma-separated)">
              <Input
                id="sup-mfgs"
                disabled={!canManage}
                value={manufacturers}
                onChange={(e) => setManufacturers(e.target.value)}
                placeholder="SKF, FAG, NSK"
              />
            </FormField>
          </div>

          {showPublicContact ? (
            <div className="grid sm:grid-cols-2 gap-3">
              <FormField id="sup-pub-email" label="Public Sales Email">
                <Input
                  id="sup-pub-email"
                  type="email"
                  disabled={!canManage}
                  value={publicEmail}
                  onChange={(e) => setPublicEmail(e.target.value)}
                />
              </FormField>
              <FormField id="sup-pub-phone" label="Public Sales Phone">
                <Input
                  id="sup-pub-phone"
                  disabled={!canManage}
                  value={publicPhone}
                  onChange={(e) => setPublicPhone(e.target.value)}
                />
              </FormField>
            </div>
          ) : null}

          {canManage ? (
            <div className="flex justify-end">
              <Button type="submit" disabled={saving}>
                {saving ? <Spinner className="h-4 w-4 mr-2" /> : null}
                Save Discovery Settings
              </Button>
            </div>
          ) : (
            <p className="text-xs text-slate-500">
              Only organization owners can update supplier discovery settings.
            </p>
          )}
        </form>
      </CardContent>
    </Card>
  );
}
