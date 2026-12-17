"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Building2, Factory, MapPin, UserPlus, Wrench } from "lucide-react";
import { useAuth } from "@/components/auth/auth-provider";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { AlertBanner, Spinner } from "@/components/ui/states";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api";
import { cn } from "@/lib/utils";
import type {
  OrganizationPublic,
  RegisterableOrgType,
  SelfRegisterableRole,
} from "@/types/api";

const EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const UUID_REGEX =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

type RegistrationMode = "new_org" | "join_org";

const ORG_TYPE_OPTIONS: Array<{
  value: RegisterableOrgType;
  label: string;
  description: string;
  icon: typeof Factory;
}> = [
  {
    value: "FACTORY",
    label: "Factory",
    description: "Discover spare parts & submit procurement requests.",
    icon: Factory,
  },
  {
    value: "SUPPLIER",
    label: "Supplier / Dealer",
    description: "List spare parts inventory & respond to requests.",
    icon: Building2,
  },
  {
    value: "REPAIR_SHOP",
    label: "Repair Shop",
    description: "List refurbished or tested recovered spare parts.",
    icon: Wrench,
  },
];

export default function RegisterPage() {
  const router = useRouter();
  const { setSession } = useAuth();

  const [mode, setMode] = React.useState<RegistrationMode>("new_org");

  // New organization state
  const [orgType, setOrgType] = React.useState<RegisterableOrgType>("FACTORY");
  const [orgName, setOrgName] = React.useState("");
  const [address, setAddress] = React.useState("");
  const [city, setCity] = React.useState("");
  const [stateName, setStateName] = React.useState("");
  const [country, setCountry] = React.useState("India");
  const [postalCode, setPostalCode] = React.useState("");
  const [latitude, setLatitude] = React.useState("");
  const [longitude, setLongitude] = React.useState("");
  const [contactEmail, setContactEmail] = React.useState("");
  const [contactPhone, setContactPhone] = React.useState("");
  const [createdOrgId, setCreatedOrgId] = React.useState<string | null>(null);

  // Join existing organization state
  const [verifiedOrgs, setVerifiedOrgs] = React.useState<OrganizationPublic[]>([]);
  const [orgsLoading, setOrgsLoading] = React.useState(false);
  const [selectedOrgId, setSelectedOrgId] = React.useState("");
  const [manualOrgId, setManualOrgId] = React.useState("");
  const [joinRole, setJoinRole] = React.useState<SelfRegisterableRole>("ORG_USER");

  // Account user state
  const [fullName, setFullName] = React.useState("");
  const [email, setEmail] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [confirmPassword, setConfirmPassword] = React.useState("");

  const [fieldErrors, setFieldErrors] = React.useState<Record<string, string>>({});
  const [submitError, setSubmitError] = React.useState<string | null>(null);
  const [geoMessage, setGeoMessage] = React.useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = React.useState(false);
  const [isSuccess, setIsSuccess] = React.useState(false);

  React.useEffect(() => {
    if (mode !== "join_org") return;
    let cancelled = false;

    async function loadOrganizations() {
      setOrgsLoading(true);
      try {
        const res = await api.organizations.list({ page: 1, page_size: 100 });
        if (!cancelled) {
          setVerifiedOrgs(res.items);
        }
      } catch {
        // Silently allow manual UUID entry if directory list fails
      } finally {
        if (!cancelled) {
          setOrgsLoading(false);
        }
      }
    }

    void loadOrganizations();
    return () => {
      cancelled = true;
    };
  }, [mode]);

  function clearError(key: string) {
    if (fieldErrors[key]) {
      setFieldErrors((prev) => {
        const copy = { ...prev };
        delete copy[key];
        return copy;
      });
    }
  }

  function handleUseBrowserLocation() {
    setGeoMessage(null);
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      setGeoMessage("Browser geolocation is not supported on this device.");
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLatitude(pos.coords.latitude.toFixed(6));
        setLongitude(pos.coords.longitude.toFixed(6));
        clearError("latitude");
        clearError("longitude");
      },
      () => {
        setGeoMessage(
          "Unable to read location permission. Enter latitude and longitude manually."
        );
      }
    );
  }

  function validatePasswordFields(errors: Record<string, string>) {
    const trimmedName = fullName.trim();
    if (!trimmedName || trimmedName.length < 2) {
      errors.full_name = "Full name must be at least 2 characters.";
    }

    const trimmedEmail = email.trim();
    if (!trimmedEmail) {
      errors.email = "Account email is required.";
    } else if (!EMAIL_REGEX.test(trimmedEmail)) {
      errors.email = "Enter a valid email address.";
    }

    const hasLetter = /[A-Za-z]/.test(password);
    const hasDigit = /\d/.test(password);
    if (password.length < 8 || password.length > 128) {
      errors.password = "Password must be between 8 and 128 characters.";
    } else if (!hasLetter || !hasDigit) {
      errors.password = "Password must include at least one letter and one digit.";
    }

    if (confirmPassword !== password) {
      errors.confirmPassword = "Passwords do not match.";
    }
  }

  function validate(): boolean {
    const errors: Record<string, string> = {};

    if (mode === "new_org" && !createdOrgId) {
      if (orgName.trim().length < 2) {
        errors.name = "Organization name must be at least 2 characters.";
      }
      if (address.trim().length < 3) {
        errors.address = "Address must be at least 3 characters.";
      }
      if (city.trim().length < 2) {
        errors.city = "City is required.";
      }
      if (stateName.trim().length < 2) {
        errors.state = "State is required.";
      }
      if (country.trim().length < 2) {
        errors.country = "Country is required.";
      }

      const latNum = Number(latitude);
      if (latitude.trim() === "" || Number.isNaN(latNum) || latNum < -90 || latNum > 90) {
        errors.latitude = "Enter a valid latitude (-90 to 90).";
      }

      const lonNum = Number(longitude);
      if (longitude.trim() === "" || Number.isNaN(lonNum) || lonNum < -180 || lonNum > 180) {
        errors.longitude = "Enter a valid longitude (-180 to 180).";
      }

      const trimmedContactEmail = contactEmail.trim();
      if (!trimmedContactEmail) {
        errors.contact_email = "Organization contact email is required.";
      } else if (!EMAIL_REGEX.test(trimmedContactEmail)) {
        errors.contact_email = "Enter a valid organization contact email.";
      }
    }

    if (mode === "join_org") {
      const targetOrgId = (manualOrgId.trim() || selectedOrgId).trim();
      if (!targetOrgId) {
        errors.organization_id = "Select an organization or enter its UUID.";
      } else if (!UUID_REGEX.test(targetOrgId)) {
        errors.organization_id = "Organization ID must be a valid UUID.";
      }
    }

    validatePasswordFields(errors);
    setFieldErrors(errors);
    return Object.keys(errors).length === 0;
  }

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitError(null);

    if (!validate()) return;

    setIsSubmitting(true);
    try {
      let targetOrgId = createdOrgId;

      if (mode === "new_org") {
        if (!targetOrgId) {
          const createdOrg = await api.organizations.create({
            name: orgName.trim(),
            org_type: orgType,
            address: address.trim(),
            city: city.trim(),
            state: stateName.trim(),
            country: country.trim() || "India",
            postal_code: postalCode.trim() || null,
            latitude: Number(latitude),
            longitude: Number(longitude),
            contact_email: contactEmail.trim().toLowerCase(),
            contact_phone: contactPhone.trim() || null,
            is_synthetic: false,
          });
          targetOrgId = createdOrg.id;
          setCreatedOrgId(createdOrg.id);
        }

        const authResponse = await api.auth.register({
          organization_id: targetOrgId,
          email: email.trim().toLowerCase(),
          password,
          full_name: fullName.trim(),
          role: "ORG_ADMIN",
        });

        setIsSuccess(true);
        setSession(authResponse);
        router.replace("/dashboard");
      } else {
        const orgId = (manualOrgId.trim() || selectedOrgId).trim();
        const authResponse = await api.auth.register({
          organization_id: orgId,
          email: email.trim().toLowerCase(),
          password,
          full_name: fullName.trim(),
          role: joinRole,
        });

        setIsSuccess(true);
        setSession(authResponse);
        router.replace("/dashboard");
      }
    } catch (err) {
      if (err instanceof ApiError) {
        setSubmitError(err.message);
        if (err.fieldErrors) {
          setFieldErrors((prev) => ({ ...prev, ...err.fieldErrors }));
        }
      } else {
        setSubmitError("An unexpected error occurred during registration.");
      }
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <Card className="w-full max-w-2xl">
      <CardHeader>
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <CardTitle className="text-xl">Create your PartSync account</CardTitle>
            <CardDescription className="mt-1">
              Onboard your organization or join an existing verified organization.
            </CardDescription>
          </div>
          <div className="inline-flex rounded-md border border-slate-200 bg-slate-100 p-0.5 self-start">
            <button
              type="button"
              onClick={() => {
                setMode("new_org");
                setSubmitError(null);
                setFieldErrors({});
              }}
              className={cn(
                "rounded px-3 py-1.5 text-xs font-medium transition-colors",
                mode === "new_org"
                  ? "bg-white text-slate-900 shadow-sm"
                  : "text-slate-600 hover:text-slate-900"
              )}
            >
              New Organization
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("join_org");
                setSubmitError(null);
                setFieldErrors({});
              }}
              className={cn(
                "rounded px-3 py-1.5 text-xs font-medium transition-colors",
                mode === "join_org"
                  ? "bg-white text-slate-900 shadow-sm"
                  : "text-slate-600 hover:text-slate-900"
              )}
            >
              Join Existing
            </button>
          </div>
        </div>
      </CardHeader>

      <CardContent className="space-y-5">
        {createdOrgId && mode === "new_org" && !isSuccess ? (
          <AlertBanner variant="info" title="Organization created">
            Organization record is saved (status: PENDING verification). Complete
            your administrator user details below to finish sign-up.
          </AlertBanner>
        ) : null}

        {isSuccess ? (
          <AlertBanner variant="success" title="Registration complete">
            Your PartSync account is ready. Redirecting to your workspace...
          </AlertBanner>
        ) : null}

        {submitError ? (
          <AlertBanner variant="error" title="Registration failed">
            {submitError}
          </AlertBanner>
        ) : null}

        <form onSubmit={handleSubmit} noValidate className="space-y-6">
          {mode === "new_org" ? (
            <div className="space-y-4">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">
                  1. Organization Type & Profile
                </h2>
                <p className="text-xs text-slate-500 mt-0.5">
                  New organizations start with PENDING verification until approved by
                  a Network Administrator.
                </p>
              </div>

              <div className="grid gap-3 sm:grid-cols-3">
                {ORG_TYPE_OPTIONS.map((option) => {
                  const Icon = option.icon;
                  const selected = orgType === option.value;
                  return (
                    <button
                      key={option.value}
                      type="button"
                      disabled={Boolean(createdOrgId) || isSubmitting || isSuccess}
                      onClick={() => setOrgType(option.value)}
                      className={cn(
                        "flex flex-col items-start rounded-md border p-3 text-left transition-colors disabled:opacity-60",
                        selected
                          ? "border-primary bg-blue-50/50 ring-1 ring-primary"
                          : "border-slate-200 bg-white hover:bg-slate-50"
                      )}
                    >
                      <Icon
                        className={cn(
                          "h-4 w-4 mb-2",
                          selected ? "text-primary" : "text-slate-500"
                        )}
                      />
                      <span className="text-xs font-semibold text-slate-900">
                        {option.label}
                      </span>
                      <span className="text-[11px] text-slate-500 mt-1 leading-snug">
                        {option.description}
                      </span>
                    </button>
                  );
                })}
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <FormField
                  id="org-name"
                  label="Organization Name"
                  required
                  error={fieldErrors.name}
                  className="sm:col-span-2"
                >
                  <Input
                    id="org-name"
                    placeholder="e.g. Vidarbha Precision Manufacturing"
                    value={orgName}
                    onChange={(e) => {
                      setOrgName(e.target.value);
                      clearError("name");
                    }}
                    aria-invalid={Boolean(fieldErrors.name)}
                    disabled={Boolean(createdOrgId) || isSubmitting || isSuccess}
                  />
                </FormField>

                <FormField
                  id="org-address"
                  label="Industrial / Street Address"
                  required
                  error={fieldErrors.address}
                  className="sm:col-span-2"
                >
                  <Textarea
                    id="org-address"
                    rows={2}
                    placeholder="Plot / Sector / Industrial Estate"
                    value={address}
                    onChange={(e) => {
                      setAddress(e.target.value);
                      clearError("address");
                    }}
                    aria-invalid={Boolean(fieldErrors.address)}
                    disabled={Boolean(createdOrgId) || isSubmitting || isSuccess}
                  />
                </FormField>

                <FormField id="org-city" label="City" required error={fieldErrors.city}>
                  <Input
                    id="org-city"
                    placeholder="e.g. Nagpur"
                    value={city}
                    onChange={(e) => {
                      setCity(e.target.value);
                      clearError("city");
                    }}
                    aria-invalid={Boolean(fieldErrors.city)}
                    disabled={Boolean(createdOrgId) || isSubmitting || isSuccess}
                  />
                </FormField>

                <FormField
                  id="org-state"
                  label="State / Province"
                  required
                  error={fieldErrors.state}
                >
                  <Input
                    id="org-state"
                    placeholder="e.g. Maharashtra"
                    value={stateName}
                    onChange={(e) => {
                      setStateName(e.target.value);
                      clearError("state");
                    }}
                    aria-invalid={Boolean(fieldErrors.state)}
                    disabled={Boolean(createdOrgId) || isSubmitting || isSuccess}
                  />
                </FormField>

                <FormField
                  id="org-country"
                  label="Country"
                  required
                  error={fieldErrors.country}
                >
                  <Input
                    id="org-country"
                    value={country}
                    onChange={(e) => {
                      setCountry(e.target.value);
                      clearError("country");
                    }}
                    aria-invalid={Boolean(fieldErrors.country)}
                    disabled={Boolean(createdOrgId) || isSubmitting || isSuccess}
                  />
                </FormField>

                <FormField
                  id="org-postal"
                  label="Postal Code"
                  error={fieldErrors.postal_code}
                >
                  <Input
                    id="org-postal"
                    placeholder="e.g. 440016"
                    value={postalCode}
                    onChange={(e) => setPostalCode(e.target.value)}
                    disabled={Boolean(createdOrgId) || isSubmitting || isSuccess}
                  />
                </FormField>

                <div className="sm:col-span-2 flex items-center justify-between pt-1">
                  <span className="text-xs font-medium text-slate-700">
                    Facility Coordinates (for nearby spare-parts discovery)
                  </span>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={handleUseBrowserLocation}
                    disabled={Boolean(createdOrgId) || isSubmitting || isSuccess}
                  >
                    <MapPin className="h-3.5 w-3.5" />
                    Use current location
                  </Button>
                </div>

                {geoMessage ? (
                  <p className="sm:col-span-2 text-xs text-amber-700">{geoMessage}</p>
                ) : null}

                <FormField
                  id="org-lat"
                  label="Latitude"
                  required
                  error={fieldErrors.latitude}
                >
                  <Input
                    id="org-lat"
                    type="number"
                    step="any"
                    placeholder="e.g. 21.0583"
                    value={latitude}
                    onChange={(e) => {
                      setLatitude(e.target.value);
                      clearError("latitude");
                    }}
                    aria-invalid={Boolean(fieldErrors.latitude)}
                    disabled={Boolean(createdOrgId) || isSubmitting || isSuccess}
                  />
                </FormField>

                <FormField
                  id="org-lon"
                  label="Longitude"
                  required
                  error={fieldErrors.longitude}
                >
                  <Input
                    id="org-lon"
                    type="number"
                    step="any"
                    placeholder="e.g. 79.0485"
                    value={longitude}
                    onChange={(e) => {
                      setLongitude(e.target.value);
                      clearError("longitude");
                    }}
                    aria-invalid={Boolean(fieldErrors.longitude)}
                    disabled={Boolean(createdOrgId) || isSubmitting || isSuccess}
                  />
                </FormField>

                <FormField
                  id="org-contact-email"
                  label="Organization Contact Email"
                  required
                  error={fieldErrors.contact_email}
                >
                  <Input
                    id="org-contact-email"
                    type="email"
                    placeholder="ops@organization.com"
                    value={contactEmail}
                    onChange={(e) => {
                      setContactEmail(e.target.value);
                      clearError("contact_email");
                    }}
                    aria-invalid={Boolean(fieldErrors.contact_email)}
                    disabled={Boolean(createdOrgId) || isSubmitting || isSuccess}
                  />
                </FormField>

                <FormField
                  id="org-contact-phone"
                  label="Contact Phone"
                  error={fieldErrors.contact_phone}
                >
                  <Input
                    id="org-contact-phone"
                    placeholder="+91-712-0000000"
                    value={contactPhone}
                    onChange={(e) => setContactPhone(e.target.value)}
                    disabled={Boolean(createdOrgId) || isSubmitting || isSuccess}
                  />
                </FormField>
              </div>
            </div>
          ) : (
            <div className="space-y-4">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">
                  1. Select Existing Organization
                </h2>
                <p className="text-xs text-slate-500 mt-0.5">
                  Choose a verified organization from the directory or paste an
                  organization UUID provided by your administrator.
                </p>
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <FormField
                  id="join-org-select"
                  label="Verified Organization"
                  hint={
                    orgsLoading
                      ? "Loading verified organizations..."
                      : verifiedOrgs.length === 0
                        ? "No verified organizations returned; enter UUID below."
                        : undefined
                  }
                  className="sm:col-span-2"
                >
                  <Select
                    id="join-org-select"
                    value={selectedOrgId}
                    onChange={(e) => {
                      setSelectedOrgId(e.target.value);
                      setManualOrgId("");
                      clearError("organization_id");
                    }}
                    disabled={orgsLoading || isSubmitting || isSuccess}
                    placeholder="Select a verified organization..."
                    options={verifiedOrgs.map((o) => ({
                      value: o.id,
                      label: `${o.name} (${o.org_type} — ${o.city})`,
                    }))}
                  />
                </FormField>

                <FormField
                  id="join-org-uuid"
                  label="Or Organization UUID"
                  error={fieldErrors.organization_id}
                >
                  <Input
                    id="join-org-uuid"
                    placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
                    value={manualOrgId}
                    onChange={(e) => {
                      setManualOrgId(e.target.value);
                      clearError("organization_id");
                    }}
                    aria-invalid={Boolean(fieldErrors.organization_id)}
                    disabled={isSubmitting || isSuccess}
                  />
                </FormField>

                <FormField id="join-role" label="Account Role" required>
                  <Select
                    id="join-role"
                    value={joinRole}
                    onChange={(e) =>
                      setJoinRole(e.target.value as SelfRegisterableRole)
                    }
                    disabled={isSubmitting || isSuccess}
                    options={[
                      { value: "ORG_USER", label: "Member (ORG_USER)" },
                      {
                        value: "ORG_ADMIN",
                        label: "Organization Admin (ORG_ADMIN)",
                      },
                    ]}
                  />
                </FormField>
              </div>
            </div>
          )}

          <div className="border-t border-slate-200 pt-5 space-y-4">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">
                2. {mode === "new_org" ? "Initial Administrator User" : "User Account Details"}
              </h2>
              <p className="text-xs text-slate-500 mt-0.5">
                Password must be 8–128 characters and contain at least one letter and
                one digit.
              </p>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <FormField
                id="reg-full-name"
                label="Full Name"
                required
                error={fieldErrors.full_name}
              >
                <Input
                  id="reg-full-name"
                  autoComplete="name"
                  placeholder="e.g. Aarav Deshmukh"
                  value={fullName}
                  onChange={(e) => {
                    setFullName(e.target.value);
                    clearError("full_name");
                  }}
                  aria-invalid={Boolean(fieldErrors.full_name)}
                  disabled={isSubmitting || isSuccess}
                />
              </FormField>

              <FormField
                id="reg-email"
                label="Account Email"
                required
                error={fieldErrors.email}
              >
                <Input
                  id="reg-email"
                  type="email"
                  autoComplete="email"
                  placeholder="user@organization.com"
                  value={email}
                  onChange={(e) => {
                    setEmail(e.target.value);
                    clearError("email");
                  }}
                  aria-invalid={Boolean(fieldErrors.email)}
                  disabled={isSubmitting || isSuccess}
                />
              </FormField>

              <FormField
                id="reg-password"
                label="Password"
                required
                error={fieldErrors.password}
              >
                <Input
                  id="reg-password"
                  type="password"
                  autoComplete="new-password"
                  placeholder="Min. 8 chars, letters + digits"
                  value={password}
                  onChange={(e) => {
                    setPassword(e.target.value);
                    clearError("password");
                  }}
                  aria-invalid={Boolean(fieldErrors.password)}
                  disabled={isSubmitting || isSuccess}
                />
              </FormField>

              <FormField
                id="reg-confirm-password"
                label="Confirm Password"
                required
                error={fieldErrors.confirmPassword}
              >
                <Input
                  id="reg-confirm-password"
                  type="password"
                  autoComplete="new-password"
                  placeholder="Re-enter password"
                  value={confirmPassword}
                  onChange={(e) => {
                    setConfirmPassword(e.target.value);
                    clearError("confirmPassword");
                  }}
                  aria-invalid={Boolean(fieldErrors.confirmPassword)}
                  disabled={isSubmitting || isSuccess}
                />
              </FormField>
            </div>
          </div>

          <Button
            type="submit"
            className="w-full"
            disabled={isSubmitting || isSuccess}
          >
            {isSubmitting ? (
              <>
                <Spinner className="h-4 w-4 text-white" />
                Creating account...
              </>
            ) : (
              <>
                <UserPlus className="h-4 w-4" />
                {mode === "new_org"
                  ? "Register Organization & Sign In"
                  : "Create Account & Sign In"}
              </>
            )}
          </Button>
        </form>
      </CardContent>

      <CardFooter className="border-t border-slate-200 pt-4 flex flex-col sm:flex-row items-center justify-between gap-2 text-xs text-slate-600">
        <span>Already have a PartSync account?</span>
        <Link href="/login" className="font-medium text-primary hover:underline">
          Sign in instead
        </Link>
      </CardFooter>
    </Card>
  );
}
