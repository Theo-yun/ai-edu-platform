#!/usr/bin/env bash
# 备份脚本共享函数：只由 backup.sh / restore.sh / drill.sh source，不直接执行。

backup_encryption_mode() {
  case "${BACKUP_ENCRYPTION:-none}" in
    none|age)
      printf '%s' "${BACKUP_ENCRYPTION:-none}"
      ;;
    *)
      echo "BACKUP_ENCRYPTION 仅支持 none 或 age，当前值不受支持" >&2
      return 1
      ;;
  esac
}

backup_is_encrypted() {
  [[ "$1" == *.age ]]
}

backup_require_age_recipient() {
  command -v age >/dev/null 2>&1 || {
    echo "BACKUP_ENCRYPTION=age 需要先安装 age 命令" >&2
    return 1
  }
  [[ -n "${BACKUP_AGE_RECIPIENT:-}" ]] || {
    echo "BACKUP_ENCRYPTION=age 需要设置 BACKUP_AGE_RECIPIENT（age 公钥）" >&2
    return 1
  }
}

backup_require_age_identity() {
  command -v age >/dev/null 2>&1 || {
    echo "恢复 age 加密备份需要先安装 age 命令" >&2
    return 1
  }
  [[ -n "${BACKUP_AGE_IDENTITY_FILE:-}" ]] || {
    echo "恢复 age 加密备份需要设置 BACKUP_AGE_IDENTITY_FILE（私钥文件）" >&2
    return 1
  }
  [[ -f "$BACKUP_AGE_IDENTITY_FILE" && -r "$BACKUP_AGE_IDENTITY_FILE" ]] || {
    echo "BACKUP_AGE_IDENTITY_FILE 不存在或不可读" >&2
    return 1
  }
}

backup_decrypt_to() {
  local archive="$1"
  local output="$2"
  backup_require_age_identity
  age --decrypt --identity "$BACKUP_AGE_IDENTITY_FILE" --output "$output" "$archive"
}

backup_remove_file() {
  local path="$1"
  [[ -e "$path" ]] || return 0
  if command -v shred >/dev/null 2>&1; then
    shred -u "$path" 2>/dev/null || rm -f "$path"
  else
    rm -f "$path"
  fi
}

backup_urlencode() {
  # 将用户名、密码或库名按 URI 组件编码，避免 @ : / ? # % 等字符破坏 PostgreSQL DSN。
  AI_EDU_BACKUP_URI_VALUE="$1" python3 -c \
    'import os, urllib.parse; print(urllib.parse.quote(os.environ["AI_EDU_BACKUP_URI_VALUE"], safe=""))'
}
