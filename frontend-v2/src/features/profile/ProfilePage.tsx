import { ArrowRight, Brain, Mail, ShieldCheck, UserRound } from "lucide-react";
import { Link } from "react-router-dom";

import { useAppContext } from "../../app/AppShell";

export function ProfilePage() {
  const { user } = useAppContext();
  const isTeacher = user.role === "teacher";
  return <div className="page profile-page">
    <header className="profile-hero"><div className="profile-avatar">{user.display_name.slice(0, 1)}</div><div><p className="eyebrow">ACCOUNT / {isTeacher ? "TEACHER" : "STUDENT"}</p><h1>{user.display_name}</h1><p>管理你的基本资料、学习身份与个性化设置。</p></div></header>
    <div className="profile-grid">
      <section className="panel profile-card"><div className="section-head"><div><p className="eyebrow">IDENTITY</p><h2>基本信息</h2></div><UserRound size={20} /></div><dl className="profile-fields"><div><dt>用户名</dt><dd>{user.username}</dd></div><div><dt>邮箱</dt><dd><Mail size={15} />{user.email}</dd></div><div><dt>身份</dt><dd>{isTeacher ? "教师" : "学生"}</dd></div>{isTeacher ? <><div><dt>授课学科</dt><dd>{user.subject || "未设置"}</dd></div><div><dt>授课年级</dt><dd>{user.teaching_grade || "未设置"}</dd></div></> : <><div><dt>年级</dt><dd>{user.grade || "未设置"}</dd></div><div><dt>学习水平</dt><dd>{user.learning_level || "未设置"}</dd></div></>}</dl></section>
      <section className="panel profile-card settings-card"><div className="section-head"><div><p className="eyebrow">PERSONALIZATION</p><h2>个性化设置</h2></div><ShieldCheck size={20} /></div><Link className="setting-link" to="/memory/profile"><span className="setting-icon"><Brain size={20} /></span><span><strong>偏好记忆</strong><small>查看、启用或停用系统保存的学习偏好</small></span><ArrowRight size={18} /></Link><p className="setting-note">你可以随时控制哪些偏好参与内容生成，也可以删除已保存的记忆。</p></section>
    </div>
  </div>;
}
