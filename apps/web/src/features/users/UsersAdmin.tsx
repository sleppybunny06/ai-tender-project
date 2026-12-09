"use client";

import { type FormEvent, useState } from "react";
import useSWR from "swr";
import { Badge, Button, Card, ErrorPanel, Field, Input, SectionTitle, Select, TableShell, cx, tableClass, CardSkeleton } from "@/components/ui";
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
  if (!me) return <CardSkeleton label="Loading users" lines={4} />;
  if (!isAdmin) return <Card className="text-[13.5px] text-ink-2">Only admins can manage users.</Card>;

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
    <div className="space-y-6">
      <AddUserForm onAdded={() => mutate()} />
      {error && <ErrorPanel message={error.detail} onRetry={() => mutate()} />}
      {actionError && <ErrorPanel message={actionError} />}
      {users && (
        <TableShell>
          <table className={tableClass.table}>
            <thead className={tableClass.thead}>
              <tr>
                <th className={tableClass.th}>Name</th>
                <th className={tableClass.th}>Email</th>
                <th className={tableClass.th}>Role</th>
                <th className={tableClass.th}>Status</th>
                <th className={tableClass.th}>Added</th>
                <th className={tableClass.th}>
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody className={tableClass.tbody}>
              {users.map((u) => (
                <UserRow key={u.id} user={u} isSelf={u.id === me.id} onPatch={(body) => patch(u.id, body)} />
              ))}
            </tbody>
          </table>
        </TableShell>
      )}
      <p className="text-[12.5px] text-ink-3">Changing a password, role or active status signs that person out everywhere.</p>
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
    <tr className={cx(tableClass.tr, "align-top")}>
      <td className={cx(tableClass.td, "font-medium text-ink")}>{user.name}</td>
      <td className={cx(tableClass.td, "text-ink-2")}>{user.email}</td>
      <td className={cx(tableClass.td, "text-ink-2")}>{user.role === "admin" ? "Admin" : "Member"}</td>
      <td className={tableClass.td}>{user.is_active ? <Badge tone="green">Active</Badge> : <Badge tone="grey">Deactivated</Badge>}</td>
      <td className={cx(tableClass.td, "whitespace-nowrap text-ink-2")}>{formatIst(user.created_at)}</td>
      <td className={cx(tableClass.td, "py-2.5")}>
        <div className="flex flex-wrap justify-end gap-1.5">
          <Button
            variant="secondary"
            size="sm"
            disabled={isSelf}
            title={isSelf ? SELF : undefined}
            onClick={() => onPatch({ role: user.role === "admin" ? "member" : "admin" })}
          >
            {user.role === "admin" ? "Make member" : "Make admin"}
          </Button>
          <Button
            variant={user.is_active ? "danger" : "secondary"}
            size="sm"
            disabled={isSelf}
            title={isSelf ? SELF : undefined}
            onClick={() => onPatch({ is_active: !user.is_active })}
          >
            {user.is_active ? "Deactivate" : "Reactivate"}
          </Button>
          <Button variant="ghost" size="sm" onClick={() => setResetting((r) => !r)}>
            Reset password
          </Button>
        </div>
        {resetting && (
          <form onSubmit={savePassword} className="mt-2.5 flex justify-end gap-2">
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
            <Button type="submit" variant="secondary" size="sm">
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
    <Card className="sm:p-7">
      <SectionTitle title="Add a user" description="They sign in with this email and the temporary password you set here." />
      <form onSubmit={submit} className="mt-6 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5 lg:items-start">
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
        <div className="lg:pt-[26px]">
          <Button type="submit" disabled={busy} className="w-full">
            Add user
          </Button>
        </div>
      </form>
      {error && (
        <p id="new-user-error" role="alert" className="mt-3 text-[13px] text-red-700">
          {error}
        </p>
      )}
    </Card>
  );
}
