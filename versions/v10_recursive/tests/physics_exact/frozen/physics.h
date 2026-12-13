#ifndef STAGE_F_PHYSICS_H
#define STAGE_F_PHYSICS_H
#ifdef __cplusplus
extern "C" {
#endif

/* Row fields: Y,C,T,J,B,B0,O,fee,waste,chips,productive,near,domestic_credit,
   external_credit,external_service,ordinary,research_work,energy_spend,
   parent_overhead,parent_transfer,parent_fee.
   Summary fields: market_price,supply,total_chips,max_relative_fiscal_error.
   Override rates <0 mean use the original mode/switching formulas. */
int f_physical_step(int n, int year, const double *constants,
 const double *country, const double *supply, const double *growth,
 const double *gridcap, const double *targets, const double *policy,
 const double *stocks, const int *previous, const int *modes,
 const unsigned char *accepted, const unsigned char *executed,
 const double *fees, const double *align, const double *skill,
 const double *overhead_rate, const double *comp_rate,
 const double *pre_overhead_rate, const double *pre_comp_rate, const double *pre_fee_rate,
 double *next_stocks, int *next_previous, double *rows, double *summary);

/* Values are [3 modes][2 branches: accepted/failure, accepted/success].
   out[0:6]=PV gain over pause, out[6:12]=transfer, out[12:18]=productive,
   out[18]=pause consumption PV, out[19]=current unlevered fund. */
int f_physical_values(int n, int year, int horizon, int focal, int grant,
 double discount, double speed, double recovery, double grant_cost,
 const double *constants, const double *country, const double *supply,
 const double *growth, const double *gridcap, const double *targets,
 const double *policy, const double *stocks, const int *previous,
 const double *align, const double *skill, double *out);

int f_physical_values_delivery(int n, int year, int horizon, int focal, int grant,
 double discount, double speed, double recovery, double grant_cost,
 const double *constants, const double *country, const double *supply,
 const double *growth, const double *gridcap, const double *targets,
 const double *policy, const double *stocks, const int *previous,
 const double *align, const double *skill, double delivery, double *out);

int f_physical_continuation(int n, int year, int steps, double discount,
 double speed, double recovery, const double *constants, const double *country,
 const double *supply, const double *growth, const double *gridcap,
 const double *targets, const double *policy, const double *stocks,
 const int *previous, const double *align, const double *skill, double *pv);

#ifdef __cplusplus
}
#endif
#endif
