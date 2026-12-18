"use client";

import * as React from "react";
import Link from "next/link";
import { Building2, MapPin, Navigation, ShieldCheck } from "lucide-react";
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
import { Select } from "@/components/ui/select";
import { EmptyState, ErrorState, LoadingState, Spinner } from "@/components/ui/states";
import { api, ApiError } from "@/lib/api";
import { formatOrgType, getVerificationBadgeVariant } from "@/lib/auth";
import type { SupplierDiscoveryResponse } from "@/types/api";

export default function SuppliersDirectoryPage() {
  const [q, setQ] = React.useState("");
  const [city, setCity] = React.useState("");
  const [manufacturer, setManufacturer] = React.useState("");
  const [radiusKm, setRadiusKm] = React.useState("");
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [data, setData] = React.useState<SupplierDiscoveryResponse | null>(null);

  const loadSuppliers = React.useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const rad = radiusKm ? Number.parseFloat(radiusKm) : undefined;
      const res = await api.suppliers.discover({
        q: q.trim() || undefined,
        city: city.trim() || undefined,
        manufacturer: manufacturer.trim() || undefined,
        radius_km: rad && Number.isFinite(rad) && rad > 0 ? rad : undefined,
        use_my_location: Boolean(rad && rad > 0),
        sort_by: rad && rad > 0 ? "distance" : "name",
        page: 1,
        page_size: 30,
      });
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to load verified suppliers.");
    } finally {
      setLoading(false);
    }
  }, [city, manufacturer, q, radiusKm]);

  const loadSuppliersRef = React.useRef(loadSuppliers);
  loadSuppliersRef.current = loadSuppliers;

  React.useEffect(() => {
    void loadSuppliersRef.current();
  }, [radiusKm]);

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Verified Supplier Network</h1>
          <p className="text-sm text-slate-500 mt-1">
            Browse verified suppliers, dealers, repair shops, and factories with discoverable surplus stock.
          </p>
        </div>
        <Link href="/search">
          <Button>Search Parts & Stock</Button>
        </Link>
      </div>

      <Card>
        <CardContent className="pt-6">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void loadSuppliers();
            }}
            className="grid gap-3 md:grid-cols-5"
          >
            <FormField id="sup-q" label="Name or Description">
              <Input
                id="sup-q"
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="Supplier name..."
              />
            </FormField>
            <FormField id="sup-city" label="City">
              <Input
                id="sup-city"
                value={city}
                onChange={(e) => setCity(e.target.value)}
                placeholder="Nagpur, Pune..."
              />
            </FormField>
            <FormField id="sup-mfg" label="Manufacturer / Brand">
              <Input
                id="sup-mfg"
                value={manufacturer}
                onChange={(e) => setManufacturer(e.target.value)}
                placeholder="SKF, FAG, Siemens..."
              />
            </FormField>
            <FormField id="sup-radius" label="Nearby Radius">
              <Select
                id="sup-radius"
                value={radiusKm}
                onChange={(e) => setRadiusKm(e.target.value)}
                options={[
                  { value: "", label: "All locations" },
                  { value: "25", label: "Within 25 km" },
                  { value: "50", label: "Within 50 km" },
                  { value: "100", label: "Within 100 km" },
                  { value: "500", label: "Within 500 km" },
                ]}
              />
            </FormField>
            <div className="flex items-end">
              <Button type="submit" className="w-full" disabled={loading}>
                {loading ? <Spinner className="h-4 w-4 mr-2" /> : null}
                Apply Filters
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      {error ? (
        <ErrorState message={error} onRetry={() => void loadSuppliers()} />
      ) : loading && !data ? (
        <LoadingState title="Discovering verified suppliers..." />
      ) : data && data.items.length === 0 ? (
        <EmptyState
          title="No verified discoverable suppliers found"
          description="Adjust your city, manufacturer, or nearby radius filters."
        />
      ) : data ? (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {data.items.map((sup) => (
            <Card key={sup.id} className="flex flex-col justify-between">
              <CardHeader className="pb-3">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <CardTitle className="text-base font-semibold">
                      <Link href={`/suppliers/${sup.id}`} className="hover:text-blue-700 hover:underline">
                        {sup.name}
                      </Link>
                    </CardTitle>
                    <CardDescription className="mt-0.5 inline-flex items-center gap-1">
                      <Building2 className="h-3.5 w-3.5" />
                      {formatOrgType(sup.org_type)}
                    </CardDescription>
                  </div>
                  <div className="flex flex-col items-end gap-1">
                    <Badge variant={getVerificationBadgeVariant(sup.verification_status)}>
                      <ShieldCheck className="h-3 w-3 mr-1" />
                      {sup.verification_status}
                    </Badge>
                    {sup.is_synthetic ? (
                      <Badge variant="outline" className="text-[10px]">
                        Synthetic Demo
                      </Badge>
                    ) : null}
                  </div>
                </div>
              </CardHeader>

              <CardContent className="space-y-3 text-xs">
                <div className="flex items-center justify-between text-slate-600">
                  <span className="inline-flex items-center gap-1">
                    <MapPin className="h-3.5 w-3.5 text-slate-400" />
                    {sup.city}, {sup.state}
                  </span>
                  {sup.distance_km != null ? (
                    <span className="inline-flex items-center gap-1 font-medium text-blue-700">
                      <Navigation className="h-3 w-3" />
                      ~{sup.distance_km} km
                    </span>
                  ) : null}
                </div>

                {sup.public_description ? (
                  <p className="text-slate-600 line-clamp-2">{sup.public_description}</p>
                ) : null}

                <div className="grid grid-cols-2 gap-2 rounded border border-slate-200 bg-slate-50 p-2">
                  <div>
                    <span className="text-slate-500 block">Verified Listings</span>
                    <span className="font-semibold text-slate-900">
                      {sup.statistics.active_verified_listings}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-500 block">Total Free Units</span>
                    <span className="font-semibold text-slate-900">
                      {sup.statistics.total_free_units}
                    </span>
                  </div>
                </div>

                {sup.supported_manufacturers.length > 0 ? (
                  <div className="flex flex-wrap gap-1">
                    {sup.supported_manufacturers.slice(0, 5).map((m) => (
                      <Badge key={m} variant="outline" className="text-[11px]">
                        {m}
                      </Badge>
                    ))}
                  </div>
                ) : null}

                <div className="pt-1 flex justify-end">
                  <Link href={`/suppliers/${sup.id}`}>
                    <Button variant="outline" size="sm">
                      View Profile
                    </Button>
                  </Link>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      ) : null}
    </div>
  );
}
