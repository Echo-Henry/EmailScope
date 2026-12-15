import csv
import io
import json
import os
import re
import hmac
import traceback
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile


def _get_pg_conn_and_expected_pwd():
    env_vars = dict(os.environ)
    base_dir = os.getenv("APP_BASE_DIR", os.path.dirname(os.path.abspath(__file__)))
    env_file = os.path.join(base_dir, ".env")
    if os.path.exists(env_file):
        with open(env_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env_vars.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    dsn = (
        env_vars.get("DATABASE_URL")
        or env_vars.get("POSTGRES_URL")
        or env_vars.get("PG_DSN")
        or "postgresql://verifier:verifier@127.0.0.1:5432/email_cache"
    )
    expected_pwd = (
        env_vars.get("PGPASSWORD")
        or env_vars.get("DB_PASSWORD")
        or env_vars.get("ADMIN_DB_PASSWORD")
        or ""
    )
    if not expected_pwd and dsn and "@" in dsn and ":" in dsn.split("@")[0]:
        creds = dsn.split("://", 1)[-1].split("@", 1)[0]
        if ":" in creds:
            expected_pwd = creds.split(":", 1)[1]

    try:
        import psycopg2 as pg
    except ImportError:
        import psycopg as pg

    conn = pg.connect(dsn) if dsn else pg.connect(
        host=env_vars.get("PGHOST", env_vars.get("DB_HOST", "127.0.0.1")),
        port=env_vars.get("PGPORT", env_vars.get("DB_PORT", "5432")),
        dbname=env_vars.get("PGDATABASE", env_vars.get("DB_NAME", "email_cache")),
        user=env_vars.get("PGUSER", env_vars.get("DB_USER", "admin")),
        password=expected_pwd,
    )
    return conn, expected_pwd, env_vars, pg


def _norm_company_name(val) -> Optional[str]:
    if val is None:
        return None
    s = re.sub(r"\s+", " ", str(val).strip().strip("\"'“”‘’"))
    return s if s else None


def _merge_company_names_semicolon(existing_val, new_val) -> Optional[str]:
    """将已有公司名与新公司名按分号拆分、去重后以 '; ' 拼接。"""
    merged = []
    seen = set()
    for raw in (existing_val, new_val):
        if raw is None:
            continue
        for part in re.split(r"[;；]+", str(raw)):
            cleaned = _norm_company_name(part)
            if cleaned:
                key = cleaned.lower()
                if key not in seen:
                    seen.add(key)
                    merged.append(cleaned)
    return "; ".join(merged) if merged else None


def _verify_db_admin_password(provided_pwd: str, expected_pwd: str, env_vars: dict, pg) -> None:
    pwd = (provided_pwd or "").strip()
    if not pwd:
        raise HTTPException(status_code=403, detail="请输入数据库管理员密码")
    if expected_pwd and not hmac.compare_digest(pwd.encode("utf-8"), expected_pwd.encode("utf-8")):
        raise HTTPException(status_code=403, detail="数据库管理员密码错误，拒绝入库")
    try:
        test_conn = pg.connect(
            host=env_vars.get("PGHOST", env_vars.get("DB_HOST", "127.0.0.1")),
            port=env_vars.get("PGPORT", env_vars.get("DB_PORT", "5432")),
            dbname=env_vars.get("PGDATABASE", env_vars.get("DB_NAME", "email_cache")),
            user=env_vars.get("PGUSER", env_vars.get("DB_USER", "admin")),
            password=pwd,
        )
        test_conn.close()
    except Exception:
        raise HTTPException(status_code=403, detail="数据库管理员认证失败，请检查密码")


def _extract_clean_domain_token(raw: str) -> str:
    s = str(raw or "").strip().lower()
    if not s or "@" in s:
        return ""
    s = re.sub(r"^https?://", "", s)
    s = s.split("/")[0].split("?")[0].split("#")[0].split(":")[0].strip("./")
    if re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,24}", s):
        return s
    return ""


def _parse_uploaded_sample_rows(filename: str, content: bytes):
    fname = (filename or "").lower()
    matrix = []

    if fname.endswith(".xlsx") or fname.endswith(".xls"):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            ws = wb.active
            for r in ws.iter_rows(values_only=True):
                if r and any(c is not None and str(c).strip() for c in r):
                    matrix.append([str(c or "").strip() for c in r])
            wb.close()
        except Exception:
            pass
    else:
        text = None
        for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk", "latin1"):
            try:
                text = content.decode(enc)
                break
            except Exception:
                continue
        if text:
            reader = csv.reader(io.StringIO(text))
            matrix = [[str(c or "").strip() for c in r] for r in reader if any((c or "").strip() for c in r)]

    if not matrix:
        return []

    headers = [str(h or "").strip().lower() for h in matrix[0]]
    email_idx = next((i for i, h in enumerate(headers) if h in ("email", "e-mail", "mail", "邮箱", "郵箱", "邮件", "邮箱地址")), None)
    dom_idx = next((i for i, h in enumerate(headers) if h in ("domain", "域名", "website", "url", "网址", "網址", "check_domain")), None)
    comp_idx = next((i for i, h in enumerate(headers) if h in ("company", "company_name", "company name", "org", "organization", "公司", "公司名", "公司名称", "公司名稱", "企业名称", "企業名稱")), None)
    name_idx = next((i for i, h in enumerate(headers) if h in ("full_name", "name", "fullname", "contact_name", "姓名", "全名", "高管姓名")), None)

    has_header = any(idx is not None for idx in (email_idx, dom_idx, comp_idx, name_idx))
    start_idx = 1 if has_header else 0

    rows = []
    for cells in matrix[start_idx:]:
        em = cells[email_idx].strip().lower() if (email_idx is not None and email_idx < len(cells)) else ""
        nm = cells[name_idx].strip() if (name_idx is not None and name_idx < len(cells)) else ""
        dom = _extract_clean_domain_token(cells[dom_idx]) if (dom_idx is not None and dom_idx < len(cells)) else ""
        c_name = _norm_company_name(cells[comp_idx]) if (comp_idx is not None and comp_idx < len(cells)) else None

        if not has_header:
            for c in cells:
                if "@" in c and not em:
                    em = c.strip().lower()
                elif not dom and _extract_clean_domain_token(c):
                    dom = _extract_clean_domain_token(c)
                elif c and not nm and not c_name:
                    c_name = _norm_company_name(c)

        if not dom and "@" in em:
            dom = em.split("@", 1)[1].strip().lower()

        if em or dom or c_name:
            rows.append({
                "full_name": nm,
                "email": em if "@" in em else "",
                "domain": dom,
                "company_name": c_name,
            })

    return rows


def _infer_sample_pattern(email: str, full_name: str = "") -> str:
    local = email.split("@")[0].strip().lower()
    if full_name:
        clean = re.sub(r"\([^)]*\)", " ", full_name).strip()
        parts = [re.sub(r"[^a-z0-9]", "", p.lower()) for p in clean.split() if re.sub(r"[^a-z0-9]", "", p.lower())]
        if len(parts) >= 2:
            f, l = parts[0], parts[-1]
            fi, li = f[0], l[0]
            mapping = {
                f"{f}.{l}": "first.last",
                f"{l}.{f}": "last.first",
                f"{fi}.{l}": "f.last",
                f"{l}.{fi}": "last.f",
                f"{f}.{li}": "first.l",
                f"{f}_{l}": "first_last",
                f"{l}_{f}": "last_first",
                f"{fi}_{l}": "f_last",
                f"{f}-{l}": "first-last",
                f"{fi}-{l}": "f-last",
                f"{f}{l}": "firstlast",
                f"{l}{f}": "lastfirst",
                f"{fi}{l}": "flast",
                f"{f}{li}": "firstl",
                f"{l}{fi}": "lastf",
                f"{f}": "first",
                f"{l}": "last",
            }
            if local in mapping:
                return mapping[local]

    if re.match(r"^[a-z]\.[a-z0-9]{2,}$", local):
        return "f.last"
    if re.match(r"^[a-z0-9]{2,}\.[a-z0-9]{2,}$", local):
        return "first.last"
    if re.match(r"^[a-z]_[a-z0-9]{2,}$", local):
        return "f_last"
    if re.match(r"^[a-z0-9]{2,}_[a-z0-9]{2,}$", local):
        return "first_last"
    if re.match(r"^[a-z]-[a-z0-9]{2,}$", local):
        return "f-last"
    if re.match(r"^[a-z0-9]{2,}-[a-z0-9]{2,}$", local):
        return "first-last"
    return "firstlast"


def _parse_uploaded_sample_bytes(filename: str, content: bytes):
    fn_lower = (filename or "").lower()
    records = []
    if fn_lower.endswith(".xlsx") or fn_lower.endswith(".xls"):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
            ws = wb.active
            rows = list(ws.iter_rows(values_only=True))
            if not rows:
                return []
            headers = [str(c or "").strip().lower() for c in rows[0]]
            email_idx = next((i for i, h in enumerate(headers) if h in ("email", "e-mail", "邮箱", "邮件", "邮箱地址")), None)
            name_idx = next((i for i, h in enumerate(headers) if h in ("full_name", "name", "fullname", "contact_name", "姓名", "全名", "高管姓名")), None)
            start_row = 1 if email_idx is not None else 0
            for r in rows[start_row:]:
                if not r:
                    continue
                if email_idx is not None:
                    em = str(r[email_idx] or "").strip().lower()
                    nm = str(r[name_idx] or "").strip() if (name_idx is not None and name_idx < len(r)) else ""
                    if "@" in em:
                        records.append((nm, em))
                else:
                    em, nm = "", ""
                    for cell in r:
                        val = str(cell or "").strip()
                        if "@" in val and not em:
                            em = val.lower()
                        elif val and not nm:
                            nm = val
                    if "@" in em:
                        records.append((nm, em))
        except ImportError:
            import pandas as pd
            df = pd.read_excel(io.BytesIO(content))
            for _, row in df.iterrows():
                em, nm = "", ""
                for k, v in row.items():
                    kl = str(k).strip().lower()
                    val = str(v or "").strip()
                    if val == "nan":
                        val = ""
                    if kl in ("email", "e-mail", "邮箱", "邮件", "邮箱地址") and "@" in val:
                        em = val.lower()
                    elif kl in ("full_name", "name", "fullname", "姓名", "全名") and val:
                        nm = val
                if not em:
                    for v in row.values:
                        val = str(v or "").strip()
                        if "@" in val:
                            em = val.lower()
                            break
                if "@" in em:
                    records.append((nm, em))
    else:
        text = None
        for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
            try:
                text = content.decode(enc)
                break
            except Exception:
                continue
        if text is None:
            text = content.decode("utf-8", errors="ignore")
        lines = [ln for ln in text.splitlines() if ln.strip()]
        if not lines:
            return []
        reader = csv.reader(lines)
        rows = list(reader)
        headers = [c.strip().lower() for c in rows[0]]
        email_idx = next((i for i, h in enumerate(headers) if h in ("email", "e-mail", "邮箱", "邮件", "邮箱地址")), None)
        name_idx = next((i for i, h in enumerate(headers) if h in ("full_name", "name", "fullname", "contact_name", "姓名", "全名", "高管姓名")), None)
        start_row = 1 if email_idx is not None else 0
        for r in rows[start_row:]:
            if not r:
                continue
            if email_idx is not None and email_idx < len(r):
                em = r[email_idx].strip().lower()
                nm = r[name_idx].strip() if (name_idx is not None and name_idx < len(r)) else ""
                if "@" in em:
                    records.append((nm, em))
            else:
                em, nm = "", ""
                for cell in r:
                    val = cell.strip()
                    if "@" in val and not em:
                        em = val.lower()
                    elif val and not nm:
                        nm = val
                if "@" in em:
                    records.append((nm, em))
    return records


def register_mode3_routes(app):
    router = APIRouter(tags=["mode3_samples"])

    @router.post("/api/admin/import-safe-samples")
    async def api_admin_import_safe_samples(
        db_password: str = Form(""),
        raw_text: str = Form(""),
        file: UploadFile = File(None),
    ):
        pwd = (db_password or "").strip()
        if not pwd:
            raise HTTPException(status_code=403, detail="请输入数据库管理员密码")

        conn, expected_pwd, env_vars, pg = _get_pg_conn_and_expected_pwd()
        try:
            if expected_pwd and pwd != expected_pwd:
                raise HTTPException(status_code=403, detail="数据库管理员密码错误，拒绝入库")
            try:
                test_conn = pg.connect(
                    host=env_vars.get("PGHOST", env_vars.get("DB_HOST", "127.0.0.1")),
                    port=env_vars.get("PGPORT", env_vars.get("DB_PORT", "5432")),
                    dbname=env_vars.get("PGDATABASE", env_vars.get("DB_NAME", "email_cache")),
                    user=env_vars.get("PGUSER", env_vars.get("DB_USER", "admin")),
                    password=pwd,
                )
                test_conn.close()
            except Exception:
                raise HTTPException(status_code=403, detail="数据库管理员认证失败，请检查密码")

            raw_records = []
            if raw_text and raw_text.strip():
                for line in raw_text.strip().splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    parts = [p.strip() for p in re.split(r"[,\t;|]+", line) if p.strip()]
                    em, nm, comp = "", "", None
                    extras = []
                    for p in parts:
                        if "@" in p and not em:
                            em = p.lower()
                        else:
                            extras.append(p)
                    if extras:
                        nm = extras[0]
                        if len(extras) >= 2:
                            comp = _norm_company_name(" ".join(extras[1:]))
                    if "@" in em:
                        raw_records.append((nm, em, comp))

            if file is not None and file.filename:
                content = await file.read()
                if content:
                    for item in _parse_uploaded_sample_rows(file.filename, content):
                        raw_records.append((item.get("full_name", ""), item.get("email", ""), _norm_company_name(item.get("company_name"))))

            dedup = {}
            for rec in raw_records:
                nm, em = rec[0], rec[1]
                comp = _norm_company_name(rec[2]) if len(rec) > 2 else None
                em = (em or "").strip().lower()
                if re.match(r"^[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}$", em):
                    if em not in dedup:
                        dedup[em] = {"name": nm, "company_name": comp}
                    else:
                        if nm and not dedup[em]["name"]:
                            dedup[em]["name"] = nm
                        if comp:
                            dedup[em]["company_name"] = _merge_company_names_semicolon(dedup[em]["company_name"], comp)

            if not dedup:
                raise HTTPException(status_code=400, detail="未检测到有效的邮箱地址，请检查输入格式")

            cur = conn.cursor()
            now = datetime.now(timezone.utc)
            details = []
            total_boosted_cache_rows = 0
            patterns_updated = 0
            patterns_created = 0

            for em, meta in dedup.items():
                nm = meta.get("name", "")
                comp_name = _norm_company_name(meta.get("company_name"))
                dom = em.split("@", 1)[1].strip().lower()
                pat = _infer_sample_pattern(em, nm)

                cur.execute(
                    """
                    SELECT email, COALESCE(validity_score, 0)
                    FROM public.email_verification_cache
                    WHERE lower(trim(split_part(email, '@', 2))) = %s
                      AND lower(trim(email)) <> %s
                    """,
                    (dom, em),
                )
                before_scores = {r[0]: float(r[1]) for r in cur.fetchall()}

                cur.execute(
                    """
                    SELECT sample_count, sample_emails, company_name
                    FROM public.domain_patterns
                    WHERE lower(trim(domain)) = %s AND pattern = %s
                    """,
                    (dom, pat),
                )
                dp_row = cur.fetchone()
                if dp_row:
                    old_cnt = int(dp_row[0] or 0)
                    raw_samples = dp_row[1]
                    existing_comp = dp_row[2] if len(dp_row) > 2 else None
                    if isinstance(raw_samples, list):
                        sample_list = [str(s).strip().lower() for s in raw_samples if str(s).strip()]
                    elif isinstance(raw_samples, str) and raw_samples.strip():
                        try:
                            _p = json.loads(raw_samples)
                            sample_list = [str(s).strip().lower() for s in _p] if isinstance(_p, list) else [raw_samples.strip().lower()]
                        except Exception:
                            sample_list = [s.strip().lower() for s in raw_samples.split(",") if s.strip()]
                    else:
                        sample_list = []
                    if em not in sample_list:
                        new_cnt = old_cnt + 1
                        sample_list.append(em)
                        action_label = f"样本数 +1 ({old_cnt} → {new_cnt})"
                        patterns_updated += 1
                    else:
                        new_cnt = old_cnt
                        action_label = f"样本已存在 (保持 {new_cnt})"
                    new_conf = round(min(0.99, 0.90 + new_cnt * 0.02), 3)
                    merged_comp = _merge_company_names_semicolon(existing_comp, comp_name)
                    if merged_comp:
                        cur.execute(
                            """
                            UPDATE public.domain_patterns
                            SET sample_count = %s, confidence = %s, sample_emails = %s, company_name = %s, updated_at = %s
                            WHERE lower(trim(domain)) = %s AND pattern = %s
                            """,
                            (new_cnt, new_conf, json.dumps(sample_list[:15], ensure_ascii=False), merged_comp, now, dom, pat),
                        )
                    else:
                        cur.execute(
                            """
                            UPDATE public.domain_patterns
                            SET sample_count = %s, confidence = %s, sample_emails = %s, updated_at = %s
                            WHERE lower(trim(domain)) = %s AND pattern = %s
                            """,
                            (new_cnt, new_conf, json.dumps(sample_list[:15], ensure_ascii=False), now, dom, pat),
                        )
                else:
                    new_cnt = 1
                    action_label = "新建命名格式 (样本数 = 1，已设为优先)"
                    patterns_created += 1
                    cur.execute(
                        """
                        INSERT INTO public.domain_patterns
                            (domain, pattern, sample_count, confidence, domain_status, sample_emails, company_name, updated_at)
                        VALUES (%s, %s, 1, 0.92, 'verified_sample', %s, %s, %s)
                        """,
                        (dom, pat, json.dumps([em], ensure_ascii=False), comp_name, now),
                    )

                cur.execute("SELECT 1 FROM public.email_verification_cache WHERE lower(trim(email)) = %s", (em,))
                if cur.fetchone():
                    cur.execute(
                        """
                        UPDATE public.email_verification_cache
                        SET verify_status = 'safe', mx_records = 'admin_verified_safe', updated_at = %s
                        WHERE lower(trim(email)) = %s
                        """,
                        (now, em),
                    )
                else:
                    cur.execute(
                        """
                        INSERT INTO public.email_verification_cache
                            (email, verify_status, is_catch_all, mx_records, updated_at)
                        VALUES (%s, 'safe', FALSE, 'admin_verified_safe', %s)
                        """,
                        (em, now),
                    )

                cur.execute(
                    """
                    SELECT email, COALESCE(validity_score, 0)
                    FROM public.email_verification_cache
                    WHERE lower(trim(split_part(email, '@', 2))) = %s
                      AND lower(trim(email)) <> %s
                    """,
                    (dom, em),
                )
                boosted_cnt = sum(1 for r_em, r_sc in cur.fetchall() if float(r_sc) > before_scores.get(r_em, 0))
                total_boosted_cache_rows += boosted_cnt

                details.append({
                    "email": em,
                    "full_name": nm or "-",
                    "domain": dom,
                    "pattern": pat,
                    "pattern_action": action_label,
                    "boosted_count": boosted_cnt,
                })

            conn.commit()
            cur.close()
            return {
                "ok": True,
                "imported_count": len(details),
                "patterns_updated": patterns_updated,
                "patterns_created": patterns_created,
                "boosted_cache_rows": total_boosted_cache_rows,
                "details": details,
            }
        finally:
            conn.close()

    @router.post("/api/admin/import-historical-patterns")
    async def api_admin_import_historical_patterns(
            raw_text: str = Form(default=""),
            db_password: str = Form(default=""),
            admin_account: str = Form(default=""),
            file: Optional[UploadFile] = File(default=None),
        ):
        try:
            conn, expected_pwd, env_vars, pg = _get_pg_conn_and_expected_pwd()
            try:
                _verify_db_admin_password(db_password, expected_pwd, env_vars, pg)
            finally:
                conn.close()

            records = []
            if raw_text and raw_text.strip():
                for line in raw_text.splitlines():
                    s = line.strip()
                    if not s:
                        continue
                    em_m = re.search(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", s)
                    if em_m:
                        em = em_m.group(0).lower()
                        rest = s.replace(em_m.group(0), "").strip(" ,;\t|")
                        parts = [p.strip(" ,;\t|") for p in re.split(r"[,\t;|]+", rest) if p.strip(" ,;\t|")]
                        name = parts[0] if parts else ""
                        comp = _norm_company_name(" ".join(parts[1:])) if len(parts) >= 2 else None
                        records.append({"email": em, "full_name": name, "domain": em.split("@", 1)[1], "company_name": comp})
                    else:
                        dom_m = re.search(r"\b[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b", s)
                        if dom_m:
                            dom_val = dom_m.group(0).lower()
                            rest_dom = re.sub(re.escape(dom_m.group(0)), "", s, count=1).strip(" ,;\t|")
                            comp_dom = _norm_company_name(rest_dom)
                            records.append({"email": "", "full_name": "", "domain": dom_val, "company_name": comp_dom})

            if file is not None and getattr(file, "filename", None):
                content_bytes = await file.read()
                if content_bytes:
                    for item in _parse_uploaded_sample_rows(file.filename, content_bytes):
                        em_v = (item.get("email") or "").strip().lower()
                        dom_v = _extract_clean_domain_token(item.get("domain") or "") or (
                            em_v.split("@", 1)[1].strip().lower() if "@" in em_v else ""
                        )
                        records.append({
                            "email": em_v,
                            "full_name": (item.get("full_name") or "").strip(),
                            "domain": dom_v,
                            "company_name": _norm_company_name(item.get("company_name")),
                        })

            if not records:
                raise HTTPException(status_code=400, detail="未解析到有效邮箱或域名记录")

            dedup = []
            seen_idx = {}
            for rec in records:
                em = (rec.get("email") or "").strip().lower()
                name = (rec.get("full_name") or "").strip()
                dom = (rec.get("domain") or "").strip().lower()
                comp = _norm_company_name(rec.get("company_name"))
                if not dom and "@" in em:
                    dom = em.split("@", 1)[1].strip().lower()
                if not dom or "." not in dom:
                    continue
                key = (dom, em, name.lower())
                if key in seen_idx:
                    if comp:
                        dedup[seen_idx[key]]["company_name"] = _merge_company_names_semicolon(
                            dedup[seen_idx[key]]["company_name"], comp
                        )
                    continue
                seen_idx[key] = len(dedup)
                dedup.append({"email": em, "full_name": name, "domain": dom, "company_name": comp})

            if not dedup:
                raise HTTPException(status_code=400, detail="没有可处理的合法域名/邮箱")

            now = datetime.now(timezone.utc)
            domains_recorded = set()
            patterns_created = 0
            patterns_updated = 0
            patterns_skipped = 0
            details = []

            _raw_conn = _get_pg_conn_and_expected_pwd()
            conn = _raw_conn[0] if isinstance(_raw_conn, tuple) else _raw_conn
            cur = conn.cursor()
            try:
                for item in dedup:
                    dom = item["domain"]
                    em = item["email"]
                    full_name = item["full_name"]
                    comp_name = _norm_company_name(item.get("company_name"))
                    domains_recorded.add(dom)

                    pat = "first.last"
                    if em and "@" in em:
                        try:
                            pat = _infer_sample_pattern(em, full_name) or "first.last"
                        except Exception:
                            pat = "first.last"

                    cur.execute(
                        "SELECT pattern, sample_emails, company_name FROM public.domain_patterns WHERE lower(trim(domain)) = %s",
                        (dom,),
                    )
                    existing_row = cur.fetchone()

                    if existing_row:
                        raw_samples = existing_row[1]
                        existing_comp = existing_row[2] if len(existing_row) > 2 else None
                        merged_comp = _merge_company_names_semicolon(existing_comp, comp_name)

                        if isinstance(raw_samples, str):
                            try:
                                parsed_samples = json.loads(raw_samples)
                            except Exception:
                                parsed_samples = [raw_samples] if raw_samples.strip() else []
                        elif isinstance(raw_samples, list):
                            parsed_samples = [x for x in raw_samples if x]
                        else:
                            parsed_samples = []

                        if len(parsed_samples) > 0:
                            if merged_comp:
                                cur.execute(
                                    "UPDATE public.domain_patterns SET company_name = %s, updated_at = %s WHERE lower(trim(domain)) = %s",
                                    (merged_comp, now, dom),
                                )
                                patterns_updated += 1
                                details.append({"domain": dom, "email": em, "company_name": merged_comp, "action": "updated_company_name"})
                            else:
                                patterns_skipped += 1
                                details.append({"domain": dom, "email": em, "action": "skipped_non_empty_samples"})
                            continue

                        new_samples = [em] if (em and "@" in em) else []
                        if not new_samples:
                            if merged_comp:
                                cur.execute(
                                    "UPDATE public.domain_patterns SET company_name = %s, updated_at = %s WHERE lower(trim(domain)) = %s",
                                    (merged_comp, now, dom),
                                )
                                patterns_updated += 1
                                details.append({"domain": dom, "domain_only": True, "company_name": merged_comp, "action": "updated_company_name"})
                            else:
                                patterns_skipped += 1
                                details.append({"domain": dom, "email": em, "action": "skipped_empty_email"})
                            continue

                        if merged_comp:
                            cur.execute(
                                "UPDATE public.domain_patterns SET sample_emails = %s, sample_count = 0, company_name = %s, updated_at = %s WHERE lower(trim(domain)) = %s",
                                (json.dumps(new_samples, ensure_ascii=False), merged_comp, now, dom),
                            )
                        else:
                            cur.execute(
                                "UPDATE public.domain_patterns SET sample_emails = %s, sample_count = 0, updated_at = %s WHERE lower(trim(domain)) = %s",
                                (json.dumps(new_samples, ensure_ascii=False), now, dom),
                            )
                        patterns_updated += 1
                        details.append({"domain": dom, "email": em, "company_name": merged_comp, "action": "filled_sample_emails"})
                    else:
                        init_samples = [em] if (em and "@" in em) else []
                        init_conf = min(0.9, round(0.5 + 0.05 * len(set(x.strip().lower() for x in init_samples if x and "@" in str(x))), 2))
                        cur.execute(
                            "INSERT INTO public.domain_patterns (domain, pattern, sample_count, confidence, domain_status, sample_emails, company_name, updated_at) VALUES (%s, %s, 0, %s, 'historical_pattern_only', %s, %s, %s)",
                            (dom, pat, init_conf, json.dumps(init_samples, ensure_ascii=False), comp_name, now),
                        )
                        patterns_created += 1
                        details.append({"domain": dom, "pattern": pat, "email": em, "company_name": comp_name, "action": "created"})

                conn.commit()
            finally:
                if hasattr(cur, "close"):
                    cur.close()
                if hasattr(conn, "close"):
                    conn.close()

            return {
                "ok": True,
                "mode": "historical_pattern_only",
                "processed_count": len(dedup),
                "domains_count": len(domains_recorded),
                "patterns_created": patterns_created,
                "patterns_updated": patterns_updated,
                "patterns_skipped": patterns_skipped,
                "cache_safe_written": 0,
                "cache_boosted_count": 0,
                "details": details[:100],
            }
        except HTTPException:
            raise
        except Exception as e:
            traceback.print_exc()
            raise HTTPException(status_code=500, detail=f"历史导入异常: {e}")

    app.include_router(router)