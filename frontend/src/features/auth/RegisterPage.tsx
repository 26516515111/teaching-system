import { useMutation } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import {
  register,
  type RegistrationRequest,
  type UserRole,
} from "../../api/auth";
import { AuthFrame, Field, Problem } from "./LoginPage";

export function RegisterPage() {
  const navigate = useNavigate();
  const [role, setRole] = useState<UserRole>("student");
  const mutation = useMutation({
    mutationFn: register,
    onSuccess: () => void navigate("/login", { replace: true }),
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const selectedRole = stringValue(data, "role") as UserRole;
    const request: RegistrationRequest = {
      email: stringValue(data, "email"),
      username: stringValue(data, "username"),
      password: stringValue(data, "password"),
      role: selectedRole,
      display_name: stringValue(data, "display_name"),
      ...(selectedRole === "student"
        ? {
            grade: stringValue(data, "grade"),
            learning_level: stringValue(data, "learning_level"),
          }
        : {
            subject: stringValue(data, "subject"),
            teaching_grade: stringValue(data, "teaching_grade"),
            teaching_style: stringValue(data, "teaching_style"),
          }),
    };
    mutation.mutate(request);
  }

  return (
    <AuthFrame>
      <h1>注册</h1>
      <form onSubmit={submit}>
        <Field label="邮箱">
          <input id="email" name="email" type="email" required />
        </Field>
        <Field label="用户名">
          <input
            id="username"
            name="username"
            required
            minLength={3}
            maxLength={32}
            pattern="[A-Za-z0-9_]+"
          />
        </Field>
        <Field label="显示名">
          <input id="display-name" name="display_name" required />
        </Field>
        <Field label="密码">
          <input
            id="password"
            name="password"
            type="password"
            minLength={12}
            required
          />
        </Field>
        <Field label="角色">
          <select
            id="role"
            name="role"
            value={role}
            onChange={(event) => setRole(event.target.value as UserRole)}
          >
            <option value="student">学生</option>
            <option value="teacher">教师</option>
          </select>
        </Field>
        {role === "student" ? (
          <>
            <Field label="年级">
              <input id="grade" name="grade" required />
            </Field>
            <Field label="学习水平">
              <input id="learning-level" name="learning_level" required />
            </Field>
          </>
        ) : (
          <>
            <Field label="学科">
              <input id="subject" name="subject" required />
            </Field>
            <Field label="授课年级">
              <input id="teaching-grade" name="teaching_grade" required />
            </Field>
            <Field label="教学风格">
              <input id="teaching-style" name="teaching_style" required />
            </Field>
          </>
        )}
        <Problem error={mutation.error} />
        <button type="submit" disabled={mutation.isPending}>
          注册
        </button>
      </form>
      <p>
        已有账号？ <Link to="/login">返回登录</Link>
      </p>
    </AuthFrame>
  );
}

function stringValue(data: FormData, name: string): string {
  return String(data.get(name) ?? "").trim();
}
