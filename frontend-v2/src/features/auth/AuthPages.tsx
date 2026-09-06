import { useMutation } from "@tanstack/react-query";
import { ArrowRight, BookOpenCheck, Eye, EyeOff, Sparkles } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { authApi, type RegistrationRequest, type UserRole } from "../../api";
import { clearPrivateData, queryClient } from "../../app/query";
import { Problem } from "../../components/AsyncState";

function AuthFrame({ title, intro, children }: { title: string; intro: string; children: React.ReactNode }) {
  return <main className="auth-layout"><section className="auth-story"><div className="auth-story-inner"><div className="brand-mark"><span className="brand-glyph"><BookOpenCheck size={20} /></span><span>知径</span></div><p className="eyebrow">TEACHING · LEARNING</p><h2>让每一次学习，<em>都有迹可循。</em></h2><p className="story-copy">把课程、练习与反馈汇成一条清晰路径，专注下一步。</p><div className="story-proof"><span className="proof-icon"><Sparkles size={15} /></span><span><strong>专注有效学习</strong><small>为教师与学生设计</small></span></div></div><div className="story-orbit orbit-one" /><div className="story-orbit orbit-two" /></section><section className="auth-card"><div className="auth-card-inner"><p className="eyebrow">教学工作台 <span>V2</span></p><h1>{title}</h1><p className="lead">{intro}</p>{children}</div></section></main>;
}

export function LoginPage() {
  const navigate = useNavigate();
  const [showPassword, setShowPassword] = useState(false);
  const mutation = useMutation({ mutationFn: authApi.login, onSuccess: async () => { clearPrivateData(); await queryClient.fetchQuery({ queryKey: ["session"], queryFn: authApi.session }); void navigate("/", { replace: true }); } });
  const submit = (event: FormEvent<HTMLFormElement>) => { event.preventDefault(); const data = new FormData(event.currentTarget); mutation.mutate({ login: String(data.get("login") ?? ""), password: String(data.get("password") ?? "") }); };
  return <AuthFrame title="欢迎回来" intro="登录后继续课程、审批或今日练习。"><form className="form-stack auth-form" onSubmit={submit}><label>用户名或邮箱<input name="login" autoComplete="username" placeholder="输入用户名或邮箱" required autoFocus /></label><label className="password-field">密码<span className="password-wrap"><input name="password" type={showPassword ? "text" : "password"} autoComplete="current-password" placeholder="输入密码" required /><button className="password-toggle" type="button" onClick={() => setShowPassword((value) => !value)} aria-label={showPassword ? "隐藏密码" : "显示密码"}>{showPassword ? <EyeOff size={17} /> : <Eye size={17} />}</button></span></label><div className="auth-options"><label className="remember"><input type="checkbox" name="remember" /> <span>保持登录</span></label><button className="text-button" type="button" disabled>忘记密码？</button></div><Problem error={mutation.error} /><button className="primary auth-submit" disabled={mutation.isPending}>{mutation.isPending ? "正在登录…" : <>登录 <ArrowRight size={17} /></>}</button></form><p className="auth-foot">还没有账号？<Link to="/register">创建账号 <ArrowRight size={14} /></Link></p></AuthFrame>;
}

export function RegisterPage() {
  const navigate = useNavigate(); const [role, setRole] = useState<UserRole>("student");
  const [codeSent, setCodeSent] = useState(false); const [cooldown, setCooldown] = useState(0);
  const sendCode = useMutation({ mutationFn: authApi.sendVerificationCode, onSuccess: (result) => { setCodeSent(true); setCooldown(result.retry_after_seconds); const timer = window.setInterval(() => setCooldown((value) => { if (value <= 1) { window.clearInterval(timer); return 0; } return value - 1; }), 1000); } });
  const mutation = useMutation({ mutationFn: authApi.register, onSuccess: () => void navigate("/login", { replace: true }) });
  const submit = (event: FormEvent<HTMLFormElement>) => { event.preventDefault(); const data = new FormData(event.currentTarget); const value = (key: string) => String(data.get(key) ?? "").trim(); const body: RegistrationRequest = { email: value("email"), username: value("username"), password: value("password"), verification_code: value("verification_code"), role, display_name: value("display_name"), ...(role === "student" ? { grade: value("grade"), learning_level: value("learning_level") } : { subject: value("subject"), teaching_grade: value("teaching_grade"), teaching_style: value("teaching_style") }) }; mutation.mutate(body); };
  const requestCode = (event: React.MouseEvent<HTMLButtonElement>) => { const email = (event.currentTarget.form?.elements.namedItem("email") as HTMLInputElement | null)?.value.trim() ?? ""; if (email) sendCode.mutate(email); };
  return (
    <AuthFrame title="创建账号" intro="先验证邮箱，再建立你的学习空间。">
      <form className="form-grid" onSubmit={submit}>
        <label className="span-2">邮箱
          <div className="code-row"><input name="email" type="email" placeholder="name@example.com" required /><button className="secondary code-button" type="button" onClick={requestCode} disabled={sendCode.isPending || cooldown > 0}>{sendCode.isPending ? "发送中…" : cooldown > 0 ? `${cooldown}s 后重发` : codeSent ? "重新发送" : "获取验证码"}</button></div>
        </label>
        <label className="span-2">邮箱验证码<input name="verification_code" inputMode="numeric" pattern="[0-9]{6}" maxLength={6} placeholder="输入 6 位验证码" required /></label>
        <label>用户名<input name="username" minLength={3} pattern="[A-Za-z0-9_]+" required /></label>
        <label>显示名<input name="display_name" required /></label>
        <label>密码<input name="password" type="password" minLength={12} required /></label>
        <label>角色<select name="role" value={role} onChange={(event) => setRole(event.target.value as UserRole)}><option value="student">学生</option><option value="teacher">教师</option></select></label>
        {role === "student" ? <><label>年级<input name="grade" required /></label><label>学习水平<input name="learning_level" required /></label></> : <><label>学科<input name="subject" required /></label><label>授课年级<input name="teaching_grade" required /></label><label className="span-2">教学风格<input name="teaching_style" required /></label></>}
        <div className="span-2"><Problem error={sendCode.error || mutation.error} /><button className="primary wide" disabled={mutation.isPending || !codeSent}>{mutation.isPending ? "正在创建…" : !codeSent ? "先获取邮箱验证码" : "创建账号"}</button></div>
      </form>
      <p className="auth-foot">已有账号？<Link to="/login">返回登录</Link></p>
    </AuthFrame>
  );
}
