"use client";

import { type FormEvent, useState } from "react";
import useSWR from "swr";
import { Badge, Button, Card, ErrorPanel, Field, Input, Select } from "@/components/ui";
import { type ApiError, apiSend, fetcher, useMe } from "@/lib/api";
import { formatIst } from "@/lib/format";
import type { User } from "@/lib/types";

const MIN_PASSWORD = 10;
const SELF = "You can't change your own access.";

export function UsersAdmin() {
  const { data: me, error: meError } = useMe();
  const isAdmin = me?.role === "admin";
  const { data: users, error, mutate } = useSWR<User[], ApiError>(isAdmin ? "users" : null, fetcher);
  const [actionError, setActionError] = useState<string | null>(null);

  if (meError) return <ErrorPanel message={meError.detail} />;
  if (!me) return <p className="text-sm text-slate-500">Loading…</p>;
  if (!isAdmin) return <Card>Only admins can manage users.</Card>;

  async function patch(id: string, body: Partial<User> | { password: string }) {
    setActionError(null);
    try {
      await apiSend("PATCH", `users/${id}`, body);
      await mutate();
      return true;
    } catch (e) {
      setActionError((e as ApiError).detail);
      return false;
    }
  }

  return (
    <div className="space-y-4">
      <AddUserForm onAdded={() => mutate()} />
      {error && <ErrorPanel message={error.detail} onRetry={() => mutate()} />}
      {actionError && <ErrorPanel message={actionError} />}
      {users && (
        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-3 py-2">Name</th>
                <th className="px-3 py-2">Email</th>
                <th className="px-3 py-2">Role</th>
                <th className="px-3 py-2">Status</th>
                <th className="px-3 py-2">Added</th>
                <th className="px-3 py-2">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {users.map((u) => (
                <UserRow key={u.id} user={u} isSelf={u.id === me.id} onPatch={(body) => patch(u.id, body)} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="text-xs text-slate-500">Changing a password, role or active status signs that person out everywhere.</p>
    </div>
  );
}

function UserRow({ user, isSelf, onPatch }: { user: User; isSelf: boolean; onPatch: (body: Partial<User> | { password: string }) => Promise<boolean> }) {
  const [resetting, setResetting] = useState(false);
  const [password, setPassword] = useState("");

  async function savePassword(e: FormEvent) {
    e.preventDefault();
    if (password.length < MIN_PASSWORD) return;
    if (await onPatch({ password })) {
      setResetting(false);
      setPassword("");
    }
  }

  return (
    <tr className="align-top">
      <td className="px-3 py-2 font-medium text-slate-900">{user.name}</td>
      <td className="px-3 py-2">{user.email}</td>
      <td className="px-3 py-2">{user.role === "admin" ? "Admin" : "Member"}</td>
      <td className="px-3 py-2">{user.is_active ? <Badge tone="green">Active</Badge> : <Badge tone="grey">Deactivated</Badge>}</td>
      <td className="whitespace-nowrap px-3 py-2 text-slate-600">{formatIst(user.created_at)}</td>
      <td className="px-3 py-2">
        <div className="flex flex-wrap gap-1">
          <Button
            variant="secondary"
            disabled={isSelf}
            title={isSelf ? SELF : undefined}
            onClick={() => onPatch({ role: user.role === "admin" ? "member" : "admin" })}
          >
            {user.role === "admin" ? "Make member" : "Make admin"}
          </Button>
          <Button
            variant={user.is_active ? "danger" : "secondary"}
            disabled={isSelf}
            title={isSelf ? SELF : undefined}
            onClick={() => onPatch({ is_active: !user.is_active })}
          >
            {user.is_active ? "Deactivate" : "Reactivate"}
          </Button>
          <Button variant="ghost" onClick={() => setResetting((r) => !r)}>
            Reset password
          </Button>
        </div>
        {resetting && (
          <form onSubmit={savePassword} className="mt-2 flex gap-2">
            <Input
              type="password"
              aria-label={`New password for ${user.name}`}
              autoComplete="new-password"
              required
              minLength={MIN_PASSWORD}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="max-w-xs"
            />
            <Button type="submit" variant="secondary">
              Save password
            </Button>
          </form>
        )}
      </td>
    </tr>
  );
}

function AddUserForm({ onAdded }: { onAdded: () => void }) {
  const empty = { name: "", email: "", role: "member", password: "" };
  const [form, setForm] = useState(empty);
  const [error, setError] = useState<string | null>(null);
  const [passwordInvalid, setPasswordInvalid] = useState(false);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (form.password.length < MIN_PASSWORD) {
      setError(`The temporary password needs at least ${MIN_PASSWORD} characters.`);
      setPasswordInvalid(true);
      return;
    }
    setPasswordInvalid(false);
    setBusy(true);
    setError(null);
    try {
      await apiSend("POST", "users", { name: form.name.trim(), email: form.email.trim(), role: form.role, password: form.password });
      setForm(empty);
      onAdded();
    } catch (err) {
      const apiErr = err as ApiError;
      setError(apiErr.status === 409 ? "A user with this email already exists." : apiErr.detail);
    } finally {
      setBusy(false);
    }
  }

  const set = (key: keyof typeof empty) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: e.target.value }));

  return (
    <Card>
      <h2 className="mb-3 text-sm font-semibold text-slate-900">Add a user</h2>
      <form onSubmit={submit} className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5 lg:items-end">
        <Field label="Name" htmlFor="new-name">
          <Input id="new-name" required value={form.name} onChange={set("name")} />
        </Field>
        <Field label="Email" htmlFor="new-email">
          <Input id="new-email" type="email" required value={form.email} onChange={set("email")} />
        </Field>
        <Field label="Role" htmlFor="new-role">
          <Select id="new-role" className="w-full" value={form.role} onChange={set("role")}>
            <option value="member">Member</option>
            <option value="admin">Admin</option>
          </Select>
        </Field>
        <Field label="Temporary password" htmlFor="new-password" hint={`At least ${MIN_PASSWORD} characters`}>
          <Input
            id="new-password"
            type="password"
            autoComplete="new-password"
            required
            minLength={MIN_PASSWORD}
            aria-invalid={passwordInvalid || undefined}
            aria-describedby={passwordInvalid ? "new-user-error" : undefined}
            value={form.password}
            onChange={set("password")}
          />
        </Field>
        <Button type="submit" disabled={busy}>
          Add user
        </Button>
      </form>
      {error && (
        <p id="new-user-error" role="alert" className="mt-2 text-sm text-red-700">
          {error}
        </p>
      )}
    </Card>
  );
}
