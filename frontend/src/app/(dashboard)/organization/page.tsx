"use client";

import * as React from "react";
import { Pencil } from "lucide-react";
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
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import {
  AlertBanner,
  ErrorState,
  LoadingState,
  Spinner,
} from "@/components/ui/states";
import { BlindDiscoveryPrivacyCard } from "@/components/blind-discovery/privacy-preferences-card";
import { SupplierProfileSettingsCard } from "@/components/suppliers/supplier-profile-settings-card";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api";
import { formatOrgType, getVerificationBadgeVariant } from "@/lib/auth";
import type { OrganizationDetail } from "@/types/api";

const EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export default function OrganizationProfilePage() {
  const { user, refreshUser } = useAuth();
  const [org, setOrg] = React.useState<OrganizationDetail | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [loadError, setLoadError] = React.useState<string | null>(null);

  const [editOpen, setEditOpen] = React.useState(false);
  const [formState, setFormState] = React.useState({
    name: "",
    address: "",
    city: "",
    state: "",
    country: "",
    postal_code: "",
    latitude: "",
    longitude: "",
    contact_email: "",
    contact_phone: "",
  });
  const [fieldErrors, setFieldErrors] = React.useState<Record<string, string>>({});
  const [saveError, setSaveError] = React.useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = React.useState<string | null>(null);
  const [saving, setSaving] = React.useState(false);

  const loadOrganization = React.useCallback(async () => {
    if (!user?.organization_id) return;
    setLoading(true);
    setLoadError(null);
    try {
      const data = await api.organizations.getById(user.organization_id);
      setOrg(data as OrganizationDetail);
    } catch (err) {
      setLoadError(
        err instanceof ApiError
          ? err.message
          : "Failed to load organization details."
      );
    } finally {
      setLoading(false);
    }
  }, [user?.organization_id]);

  React.useEffect(() => {
    void loadOrganization();
  }, [loadOrganization]);

  function openEditDialog() {
    if (!org) return;
    setFormState({
      name: org.name,
      address: org.address ?? "",
      city: org.city,
      state: org.state,
      country: org.country,
      postal_code: org.postal_code ?? "",
      latitude: String(org.latitude),
      longitude: String(org.longitude),
      contact_email: org.contact_email ?? "",
      contact_phone: org.contact_phone ?? "",
    });
    setFieldErrors({});
    setSaveError(null);
    setEditOpen(true);
  }

  function validateEditForm(): boolean {
    const errors: Record<string, string> = {};
    if (formState.name.trim().length < 2) {
      errors.name = "Organization name must be at least 2 characters.";
    }
    if (formState.address.trim().length < 3) {
      errors.address = "Address must be at least 3 characters.";
    }
    if (formState.city.trim().length < 2) {
      errors.city = "City is required.";
    }
    if (formState.state.trim().length < 2) {
      errors.state = "State is required.";
    }
    const lat = Number(formState.latitude);
    if (formState.latitude.trim() === "" || Number.isNaN(lat) || lat < -90 || lat > 90) {
      errors.latitude = "Latitude must be between -90 and 90.";
    }
    const lon = Number(formState.longitude);
    if (formState.longitude.trim() === "" || Number.isNaN(lon) || lon < -180 || lon > 180) {
      errors.longitude = "Longitude must be between -180 and 180.";
    }
    if (!EMAIL_REGEX.test(formState.contact_email.trim())) {
      errors.contact_email = "Enter a valid contact email.";
    }

    setFieldErrors(errors);
    return Object.keys(errors).length === 0;
  }

  async function handleSave(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaveError(null);
    if (!validateEditForm()) return;

    setSaving(true);
    try {
      const updated = await api.organizations.updateMe({
        name: formState.name.trim(),
        address: formState.address.trim(),
        city: formState.city.trim(),
        state: formState.state.trim(),
        country: formState.country.trim(),
        postal_code: formState.postal_code.trim() || null,
        latitude: Number(formState.latitude),
        longitude: Number(formState.longitude),
        contact_email: formState.contact_email.trim().toLowerCase(),
        contact_phone: formState.contact_phone.trim() || null,
      });
      setOrg(updated);
      setEditOpen(false);
      setSaveSuccess("Organization profile updated successfully.");
      await refreshUser();
    } catch (err) {
      if (err instanceof ApiError) {
        setSaveError(err.message);
        if (err.fieldErrors) {
          setFieldErrors((prev) => ({ ...prev, ...err.fieldErrors }));
        }
      } else {
        setSaveError("Failed to update organization profile.");
      }
    } finally {
      setSaving(false);
    }
  }

  const canEdit =
    user?.role === "ORG_ADMIN" || user?.role === "NETWORK_ADMIN";

  if (loading) {
    return (
      <LoadingState
        title="Loading organization profile"
        description="Fetching your organization record..."
      />
    );
  }

  if (loadError || !org) {
    return (
      <ErrorState
        title="Unable to load organization"
        message={loadError ?? "Organization record unavailable."}
        onRetry={() => void loadOrganization()}
      />
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            Organization Profile
          </h1>
          <p className="text-sm text-slate-600 mt-1">
            Verified identity, location coordinates, and contact details for{" "}
            <span className="font-medium text-slate-900">{org.name}</span>.
          </p>
        </div>

        {canEdit ? (
          <Button size="sm" onClick={openEditDialog}>
            <Pencil className="h-4 w-4" />
            Edit Details
          </Button>
        ) : null}
      </div>

      {saveSuccess ? (
        <AlertBanner variant="success">{saveSuccess}</AlertBanner>
      ) : null}

      {!canEdit ? (
        <AlertBanner variant="info">
          You are signed in as a Member (ORG_USER). Only Organization Admins can
          modify organization profile details.
        </AlertBanner>
      ) : null}

      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Identity & Status</CardTitle>
            <CardDescription>
              Network registration metadata for your organization.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            <div className="flex items-center justify-between border-b border-slate-100 pb-2">
              <span className="text-slate-500">Organization Name</span>
              <span className="font-medium text-slate-900">{org.name}</span>
            </div>
            <div className="flex items-center justify-between border-b border-slate-100 pb-2">
              <span className="text-slate-500">Type</span>
              <Badge variant="info">{formatOrgType(org.org_type)}</Badge>
            </div>
            <div className="flex items-center justify-between border-b border-slate-100 pb-2">
              <span className="text-slate-500">Verification Status</span>
              <Badge variant={getVerificationBadgeVariant(org.verification_status)}>
                {org.verification_status}
              </Badge>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-500">Organization ID</span>
              <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-700">
                {org.id}
              </code>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Location & Contact</CardTitle>
            <CardDescription>
              Used for geospatial spare-parts distance matching.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            <div className="flex items-start justify-between gap-4 border-b border-slate-100 pb-2">
              <span className="text-slate-500 shrink-0">Address</span>
              <span className="text-right text-slate-900">
                {org.address}
                <br />
                {org.city}, {org.state}, {org.country}{" "}
                {org.postal_code ? `- ${org.postal_code}` : ""}
              </span>
            </div>
            <div className="flex items-center justify-between border-b border-slate-100 pb-2">
              <span className="text-slate-500">Coordinates</span>
              <span className="font-mono text-xs text-slate-800">
                {org.latitude}, {org.longitude}
              </span>
            </div>
            <div className="flex items-center justify-between border-b border-slate-100 pb-2">
              <span className="text-slate-500">Contact Email</span>
              <span className="text-slate-900">{org.contact_email}</span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-500">Contact Phone</span>
              <span className="text-slate-900">{org.contact_phone || "—"}</span>
            </div>
          </CardContent>
        </Card>
      </div>

      <Dialog open={editOpen} onOpenChange={setEditOpen}>
        <DialogContent onClose={() => setEditOpen(false)}>
          <DialogHeader>
            <DialogTitle>Edit Organization Details</DialogTitle>
            <DialogDescription>
              Update facility address, coordinates, or contact information.
            </DialogDescription>
          </DialogHeader>

          <form onSubmit={handleSave} className="mt-4 space-y-4">
            {saveError ? (
              <AlertBanner variant="error">{saveError}</AlertBanner>
            ) : null}

            <div className="grid gap-3 sm:grid-cols-2">
              <FormField
                id="edit-org-name"
                label="Organization Name"
                required
                error={fieldErrors.name}
                className="sm:col-span-2"
              >
                <Input
                  id="edit-org-name"
                  value={formState.name}
                  onChange={(e) =>
                    setFormState((s) => ({ ...s, name: e.target.value }))
                  }
                  aria-invalid={Boolean(fieldErrors.name)}
                />
              </FormField>

              <FormField
                id="edit-org-address"
                label="Address"
                required
                error={fieldErrors.address}
                className="sm:col-span-2"
              >
                <Textarea
                  id="edit-org-address"
                  rows={2}
                  value={formState.address}
                  onChange={(e) =>
                    setFormState((s) => ({ ...s, address: e.target.value }))
                  }
                  aria-invalid={Boolean(fieldErrors.address)}
                />
              </FormField>

              <FormField
                id="edit-org-city"
                label="City"
                required
                error={fieldErrors.city}
              >
                <Input
                  id="edit-org-city"
                  value={formState.city}
                  onChange={(e) =>
                    setFormState((s) => ({ ...s, city: e.target.value }))
                  }
                  aria-invalid={Boolean(fieldErrors.city)}
                />
              </FormField>

              <FormField
                id="edit-org-state"
                label="State"
                required
                error={fieldErrors.state}
              >
                <Input
                  id="edit-org-state"
                  value={formState.state}
                  onChange={(e) =>
                    setFormState((s) => ({ ...s, state: e.target.value }))
                  }
                  aria-invalid={Boolean(fieldErrors.state)}
                />
              </FormField>

              <FormField
                id="edit-org-lat"
                label="Latitude"
                required
                error={fieldErrors.latitude}
              >
                <Input
                  id="edit-org-lat"
                  type="number"
                  step="any"
                  value={formState.latitude}
                  onChange={(e) =>
                    setFormState((s) => ({ ...s, latitude: e.target.value }))
                  }
                  aria-invalid={Boolean(fieldErrors.latitude)}
                />
              </FormField>

              <FormField
                id="edit-org-lon"
                label="Longitude"
                required
                error={fieldErrors.longitude}
              >
                <Input
                  id="edit-org-lon"
                  type="number"
                  step="any"
                  value={formState.longitude}
                  onChange={(e) =>
                    setFormState((s) => ({ ...s, longitude: e.target.value }))
                  }
                  aria-invalid={Boolean(fieldErrors.longitude)}
                />
              </FormField>

              <FormField
                id="edit-org-email"
                label="Contact Email"
                required
                error={fieldErrors.contact_email}
              >
                <Input
                  id="edit-org-email"
                  type="email"
                  value={formState.contact_email}
                  onChange={(e) =>
                    setFormState((s) => ({ ...s, contact_email: e.target.value }))
                  }
                  aria-invalid={Boolean(fieldErrors.contact_email)}
                />
              </FormField>

              <FormField id="edit-org-phone" label="Contact Phone">
                <Input
                  id="edit-org-phone"
                  value={formState.contact_phone}
                  onChange={(e) =>
                    setFormState((s) => ({ ...s, contact_phone: e.target.value }))
                  }
                />
              </FormField>
            </div>

            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => setEditOpen(false)}
                disabled={saving}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={saving}>
                {saving ? (
                  <>
                    <Spinner className="h-4 w-4 text-white" />
                    Saving...
                  </>
                ) : (
                  "Save Changes"
                )}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <SupplierProfileSettingsCard />
      <BlindDiscoveryPrivacyCard />
    </div>
  );
}
