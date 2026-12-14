/* SPDX-License-Identifier: GPL-3.0-only */
/* Inject immediate native errors and a delayed renewal after the user has
 * withdrawn consent to receive calls under the former profile. */
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <assert.h>
#define pjsua_acc_del2 refused_delete
#define pjsua_acc_set_registration refused_unregister
#define pjsua_acc_is_valid valid_account
#define pjsua_acc_get_user_data account_data
#define pjsua_verify_sip_url valid_uri
#define pjsua_call_answer record_answer
#include "../engine.c"

static unsigned answer_code;
pj_status_t refused_delete(pjsua_acc_id id, const pjsua_acc_del_param *params)
{
    assert(id == 4 && !params->force);
    return PJ_EBUSY;
}
pj_status_t refused_unregister(pjsua_acc_id id, pj_bool_t renew)
{
    assert(id == 4 && !renew);
    return PJ_EBUSY;
}
pj_bool_t valid_account(pjsua_acc_id id) { return id == 4; }
void *account_data(pjsua_acc_id id) { assert(id == 4); return (void *)(uintptr_t)1; }
pj_status_t valid_uri(const char *url) { (void)url; return PJ_SUCCESS; }
pj_status_t record_answer(pjsua_call_id id, unsigned code, const pj_str_t *reason,
                          const pjsua_msg_data *msg)
{
    (void)id; (void)reason; (void)msg;
    answer_code = code;
    return PJ_SUCCESS;
}
static void check_late_renewal(void)
{
    struct pjsip_regc_cbparam result = {0};
    result.code = 200;
    result.expiration = 120;
    pjsua_reg_info info = {0};
    info.cbparam = &result;
    info.renew = PJ_TRUE;
    on_reg_state(4, &info);
    answer_code = 0;
    on_incoming(4, 0, NULL);
    assert(!engine.registered && !engine.call.token && answer_code == 486);
}
int main(void)
{
    engine.started = engine.registered = engine.wants_registration = 1;
    engine.epoch = 1;
    engine.account = 4;
    assert(ms_unregister(1) == PJ_EBUSY);
    check_late_renewal();
    engine.registered = engine.wants_registration = 1;
    /* The failure is injected before credentials are accessed by PJ. */
    char placeholder[] = {'x', 0};
    assert(ms_register(2, "127.0.0.1", "7101", placeholder) == PJ_EBUSY);
    assert(engine.epoch == 2 && engine.account == 4);
    check_late_renewal();
    return 0;
}
