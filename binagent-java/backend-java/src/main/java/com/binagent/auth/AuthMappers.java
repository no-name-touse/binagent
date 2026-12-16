package com.binagent.auth;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.binagent.auth.AuthEntities.*;
import org.apache.ibatis.annotations.Insert;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

public final class AuthMappers {

    private AuthMappers() {}

    @Mapper
    public interface UserMapper extends BaseMapper<User> {
        @Select("SELECT * FROM users WHERE id = #{id} FOR UPDATE")
        User lockById(@Param("id") String id);

        @Select("SELECT * FROM users WHERE email = #{email} FOR UPDATE")
        User lockByEmail(@Param("email") String email);
    }

    @Mapper
    public interface AuthSessionMapper extends BaseMapper<AuthSession> {}

    @Mapper
    public interface EmailCodeMapper extends BaseMapper<EmailCode> {
        @Insert("INSERT INTO email_login_codes (email) VALUES (#{email}) ON CONFLICT (email) DO NOTHING")
        void ensureRow(@Param("email") String email);

        @Select("SELECT * FROM email_login_codes WHERE email = #{email} FOR UPDATE")
        EmailCode lockByEmail(@Param("email") String email);
    }

    @Mapper
    public interface PasswordResetCodeMapper extends BaseMapper<PasswordResetCode> {}

    @Mapper
    public interface RateLimitMapper extends BaseMapper<RateLimit> {
        @Select("""
                INSERT INTO auth_rate_limits (key, count, expires_at)
                VALUES (#{key}, 1, #{now} + 3600)
                ON CONFLICT (key) DO UPDATE SET
                    count = CASE WHEN auth_rate_limits.expires_at <= #{now} THEN 1 ELSE auth_rate_limits.count + 1 END,
                    expires_at = CASE WHEN auth_rate_limits.expires_at <= #{now} THEN #{now} + 3600 ELSE auth_rate_limits.expires_at END
                RETURNING CASE WHEN count > #{limit} THEN GREATEST(1, expires_at - #{now}) ELSE 0 END
                """)
        long incrementAndGetWait(@Param("key") String key, @Param("limit") int limit, @Param("now") long now);
    }
}
