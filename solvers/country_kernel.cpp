// Payoff evaluator for the frozen v6/v7 country economy.
// The Python reference supplies all random inputs and political-game tables.
// No fast-math, no change to physical or financial transitions.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <limits>
#include <array>
namespace {
constexpr int NMAX=3, FIELDS=10, METRICS=12, DYNAMIC_METRICS=15;
enum Const { FUND, COMP, SWITCH, INERTIA, RD, RE, AMORT, PERSIST, DEBTCAP,
  RESEARCH_COST, RESEARCH_FRAC, RESEARCH_SCALE, FLOOR, JUMP0, JUMP1, JUMP2,
  OVER0, OVER1, OVER2, ALPHA0, EXEC0=25 };
enum Field { GDP, PPP, K0, HINIT, EINIT, EC, ACCESS, EXTACCESS, ORDINARY, POWER };
struct Tables {
    int S,P; const int8_t *choices; const int32_t *transitions;
    const double *cdf; const int32_t *initial;
    int memory=1; const double *rule_fees=nullptr; const int32_t *rule_changed=nullptr;
};
inline double demand(double p,const double *w,const double *a,const double *cap,
                     const double *ec,int n) {
    double sum=0;
    for(int j=0;j<n;++j) sum+=std::min(cap[j],std::min(w[j]/p,a[j]/(p+ec[j])));
    return sum;
}
// Identical 36-step market bracket as the original model. If the floor
// clears, all 36 decisions would lower hi; shortcut that common case.
// At equal local prices, try a quadratic active-set root and validate the
// two adjacent dyadic grid points. Otherwise retain all 36 original steps.
inline double market(int n,const double *w,const double *a,const double *cap,
                      const double *ec,double supply,double floor,int analytic) {
    double total=0; for(int j=0;j<n;++j) total+=w[j];
    double hi0=std::max(floor,total/supply);
    if(hi0==floor) return floor;
    if(demand(floor,w,a,cap,ec,n)<=supply)
        return floor+std::ldexp(hi0-floor,-36);
    bool equal=true;for(int j=1;j<n;++j) equal=equal&&(ec[j]==ec[0]);
    if(analytic && equal) {
        const double e=ec[0], units=68719476736.0, span=hi0-floor;
        double l=floor,h=hi0;
        for(int iter=0;iter<5;++iter) {
            double mid=(l+h)*.5,A=0,B=0,C=0;
            for(int j=0;j<n;++j) {
                double d1=w[j]/mid,d2=a[j]/(mid+e);
                if(cap[j]<=d1 && cap[j]<=d2) C+=cap[j];
                else if(d1<=d2) B+=w[j];
                else A+=a[j];
            }
            double T=supply-C;
            if(T>1e-13*supply) {
                double b=T*e-A-B;
                double disc=std::sqrt(b*b+4*T*B*e);
                double root=b<0 ? (-b+disc)/(2*T) :
                   (b+disc>0 ? (2*B*e)/(b+disc) : 0.);
                if(std::isfinite(root)&&root>=floor&&root<=hi0) {
                    double idx=std::ceil((root-floor)/span*units);
                    for(int delta=-1;delta<=1;++delta) {
                        double k=idx+delta;
                        if(k<1||k>units)continue;
                        double p=floor+span*(k/units), q=floor+span*((k-1)/units);
                        if(demand(q,w,a,cap,ec,n)>supply &&
                           demand(p,w,a,cap,ec,n)<=supply) return p;
                    }
                }
            }
            if(demand(mid,w,a,cap,ec,n)>supply)l=mid;else h=mid;
        }
    }
    double lo=floor,hi=hi0;
    for(int k=0;k<36;++k) {
        double mid=(lo+hi)*.5;
        if(demand(mid,w,a,cap,ec,n)>supply)lo=mid;else hi=mid;
    }
    return hi;
}
inline int run_path(const double *pol,int n,int paths,int years,int path,
 const double *c,const double *country,const double *supply,const double *growth,
 const double *gridcap,const double *weights,const double *targets,
 const int32_t *initial,const double *tape,const double *projects,
 const Tables &tables,int analytic,double *out) {
    double K[NMAX],H[NMAX],E[NMAX],D[NMAX]={},F[NMAX]={1,1,1};
    double ld[NMAX]={},le[NMAX]={},U[NMAX]={},Csum[NMAX]={};
    double totalY[NMAX]={},Jsum[NMAX]={},Bsum[NMAX]={},Asum[NMAX]={},
      Rsum[NMAX]={},pausecount[NMAX]={},changes[NMAX]={},streak[NMAX]={},final[NMAX];
    const bool dynamic=tables.memory==2;
    const int metrics=dynamic?DYNAMIC_METRICS:METRICS;
    double rule_changes[NMAX]={},rule_spending[NMAX]={},central_count[NMAX]={};
    int z[NMAX],lastz[NMAX],prev[NMAX],pstate[NMAX]={},constitution[NMAX];
    double credit[NMAX][2],ec[NMAX];
    for(int j=0;j<n;++j) {
        const double *v=country+j*FIELDS,*p=pol+j*8;
        K[j]=v[K0];H[j]=v[HINIT];E[j]=v[EINIT];final[j]=v[GDP];
        z[j]=initial[path*n+j];lastz[j]=z[j];constitution[j]=(int)p[7];
        prev[j]=constitution[j]>=0?0:-1;
        if(constitution[j]>=0)pstate[j]=tables.initial[constitution[j]];
        ec[j]=v[EC];
        credit[j][0]=std::clamp(p[4],0.,2.);
        credit[j][1]=std::clamp(p[4]+p[5],0.,2.);
    }
    for(int t=0;t<years;++t) {
        double Y[NMAX],frontier[NMAX],B0[NMAX],ordinary[NMAX],request[NMAX];
        double pd[NMAX],pe[NMAX],sd[NMAX],se[NMAX],nd[NMAX],ne[NMAX],J[NMAX],rule_fee[NMAX]={};
        int mode[NMAX],project[NMAX]={};bool pause[NMAX]={},change[NMAX],accepted[NMAX],executed[NMAX];
        size_t off=((size_t)t*3*paths+path)*n;
        double ext_total=0,pool=0;
        for(int j=0;j<n;++j) {
            const double *v=country+j*FIELDS,*p=pol+j*8;
            Y[j]=final[j];
            double I=std::log1p(D[j]/c[RESEARCH_SCALE]),jumps=0;
            for(int k=0;k<3;++k)jumps+=c[JUMP0+k]*(I>=k+1.);
            frontier[j]=1+.1*I+jumps;
            double remaining=std::numeric_limits<double>::infinity();
            for(int k=0;k<3;++k)if(D[j]<targets[k]){remaining=targets[k]-D[j];break;}
            bool near=remaining<=4*std::min(H[j],E[j])*c[RESEARCH_FRAC];
            mode[j]=(int)p[z[j]+2*near];
            B0[j]=c[FUND]*Y[j];ordinary[j]=v[ORDINARY]*Y[j];
            request[j]=credit[j][near]*B0[j];
            if(constitution[j]>=0) {
                const int g=constitution[j],s=pstate[j];
                const size_t base=((size_t)g*tables.S+s)*tables.P;
                const double r=projects[((size_t)t*paths+path)*n+j];
                int k=0;
                for(;k<tables.P-1&&r>tables.cdf[base+k];++k){}
                project[j]=k;
                size_t state=((size_t)g*3+t%3)*2+z[j];
                if(dynamic) {
                    state=state*2+lastz[j];
                    const size_t ci=((size_t)g*2+z[j])*2+lastz[j];
                    rule_fee[j]=tables.rule_fees[ci];
                    rule_changes[j]+=tables.rule_changed[ci];
                }
                size_t index=((state*tables.S+s)*3+prev[j])*tables.P+k;
                int chosen=tables.choices[index];
                pause[j]=chosen==3;mode[j]=pause[j]?prev[j]:chosen;
            }
            change[j]=prev[j]>=0&&mode[j]!=prev[j];
            double alpha=c[ALPHA0+z[j]*3+mode[j]];
            if(mode[j]==2 && c[INERTIA]!=0) alpha*=1-c[INERTIA]*(-std::expm1(-streak[j]/8));
            accepted[j]=(tape[off+j]<alpha)&&!pause[j];
            executed[j]=accepted[j]&&(tape[off+(size_t)paths*n+j]<c[EXEC0+z[j]*3+mode[j]]);
            pd[j]=c[AMORT]*ld[j];pe[j]=c[AMORT]*le[j];
            sd[j]=pd[j]+c[RD]*ld[j];se[j]=pe[j]+c[RE]*le[j];
            double room=std::max(c[DEBTCAP]*Y[j]-(ld[j]-pd[j]+le[j]-pe[j]),0.);
            double loan=std::min(request[j],room)*executed[j];
            nd[j]=std::min(loan*(1-p[6]),B0[j]);
            ne[j]=std::min(loan*p[6],B0[j]*v[EXTACCESS]);
            pool+=B0[j];ext_total+=ne[j];
        }
        pool*=.5;
        double ratio=std::min(1.,ext_total>0?pool/ext_total:1.);
        double W[NMAX],H0[NMAX],E0[NMAX],Ecap[NMAX],a[NMAX],cap[NMAX];
        for(int j=0;j<n;++j) {
            const double *v=country+j*FIELDS;
            ne[j]*=ratio;
            double B=B0[j]+nd[j]+ne[j]-sd[j]-se[j];
            double O=pause[j]?0.:std::min(B,(c[OVER0+mode[j]]+c[SWITCH]*change[j])*B0[j]);
            if(dynamic) {
                double institutional=std::min(B,rule_fee[j]*B0[j]);
                double execution=pause[j]?0.:(c[OVER0+mode[j]]+c[SWITCH]*change[j])*B0[j];
                O=std::min(B,institutional+execution);
                rule_spending[j]+=institutional;
                central_count[j]+=(mode[j]==2)&&!pause[j];
            }
            double transfer=accepted[j]*(mode[j]==1)*std::min(c[COMP]*B,std::max(B-O,0.));
            J[j]=executed[j]*std::max(B-O-transfer,0.);
            double refund=B-O-transfer-J[j];
            double C=Y[j]-ordinary[j]-B0[j]-nd[j]+sd[j]+transfer+refund;
            ld[j]+=nd[j]-pd[j];le[j]+=ne[j]-pe[j];
            if(B< -1e-9||C<0||(ld[j]+le[j])/Y[j]>c[DEBTCAP]+1e-8||!std::isfinite(C)
               ||std::abs(Y[j]+ne[j]-se[j]-C-ordinary[j]-O-J[j])>1e-7*std::max(1.,Y[j]))return 1;
            W[j]=.40*J[j];H0[j]=.88*H[j];E0[j]=.95*E[j];
            Ecap[j]=std::max(E0[j],gridcap[(size_t)t*n+j]);
            a[j]=std::max(W[j]+ec[j]*(E0[j]-H0[j]),0.);
            cap[j]=std::min(v[ACCESS]*supply[t],std::max(Ecap[j]-H0[j],0.));
            Csum[j]+=weights[t]*C/v[GDP];totalY[j]+=Y[j];Bsum[j]+=B;Jsum[j]+=J[j];
            Asum[j]+=accepted[j];Rsum[j]+=executed[j];pausecount[j]+=pause[j];
        }
        double price=market(n,W,a,cap,ec,supply[t],c[FLOOR],analytic),qsum=0.;
        for(int j=0;j<n;++j) {
            const double *v=country+j*FIELDS;
            double Q=std::min(cap[j],std::min(W[j]/price,a[j]/(price+ec[j])));qsum+=Q;
            double chip=Q*price;
            double energy=std::min(std::max(W[j]-chip,0.),std::max(Ecap[j]-E0[j],0.)*ec[j]);
            double work=std::min(.15*J[j]*v[PPP]/c[RESEARCH_COST],std::min(H[j],E[j])*c[RESEARCH_FRAC]);
            double research=work*c[RESEARCH_COST]/v[PPP];
            double adopt=frontier[j]>F[j]+1e-12?.15*J[j]:0.;
            double extra=J[j]-chip-energy-research-adopt;
            if(extra< -1e-7)return 1;
            K[j]=.96*K[j]+(ordinary[j]+extra)*v[PPP];
            H[j]=H0[j]+Q;E[j]=E0[j]+energy/ec[j];D[j]+=work;
            F[j]+=(frontier[j]-F[j])*(-std::expm1(-20*adopt/Y[j]));
            if(constitution[j]>=0&&executed[j]&&J[j]>0&&(extra>0||work>0||Q>0||energy>0)) {
                int next=tables.transitions[((size_t)constitution[j]*tables.S+pstate[j])*tables.P+project[j]];
                changes[j]+=next!=pstate[j];pstate[j]=next;
            }
            final[j]=v[GDP]*std::pow(K[j]/v[K0],.65)*F[j]*growth[t+1];
            U[j]+=weights[t]*std::log(final[j]/v[GDP]);
            streak[j]=mode[j]==2?streak[j]+1:std::max(0.,streak[j]-1);
            prev[j]=mode[j];lastz[j]=z[j];
            if(!(tape[off+2*(size_t)paths*n+j]<c[PERSIST]))z[j]=1-z[j];
        }
        if(qsum-supply[t]>1e-7)return 1;
    }
    for(int j=0;j<n;++j) {
        double *r=out+j*metrics;
        r[0]=U[j];r[1]=Csum[j];r[2]=final[j];r[3]=Jsum[j];r[4]=Bsum[j];r[5]=totalY[j];
        r[6]=Asum[j]/years;r[7]=Rsum[j]/years;r[8]=pausecount[j]/years;
        r[9]=std::log1p(D[j]/c[RESEARCH_SCALE]);r[10]=std::min(H[j],E[j]);r[11]=changes[j];
        if(dynamic) {r[12]=rule_changes[j];r[13]=rule_spending[j];r[14]=central_count[j]/years;}
    }
    return 0;
}
}
int evaluate_impl(const double *policies,int64_t profiles,int n,int paths,int years,int workers,
 const double *c,const double *country,const double *supply,const double *growth,const double *gridcap,
 const double *weights,const double *targets,const int32_t *initial,const double *tape,const double *projects,
 const Tables &tables,int analytic,int pathwise,double *output) {
    const int metrics=tables.memory==2?DYNAMIC_METRICS:METRICS;
    int status=0;
    #pragma omp parallel for num_threads(workers) schedule(static) reduction(max:status)
    for(int64_t i=0;i<profiles;++i) {
        double sums[NMAX*DYNAMIC_METRICS]={};
        for(int p=0;p<paths;++p) {
            double result[NMAX*DYNAMIC_METRICS];
            int failed=run_path(policies+i*n*8,n,paths,years,p,c,country,supply,growth,gridcap,
                     weights,targets,initial,tape,projects,tables,analytic,result);
            status=std::max(status,failed);if(failed)continue;
            if(pathwise)std::copy(result,result+n*metrics,output+(i*paths+p)*n*metrics);
            else for(int j=0;j<n*metrics;++j)sums[j]+=result[j];
        }
        if(!pathwise)for(int j=0;j<n*metrics;++j)output[i*n*metrics+j]=sums[j]/paths;
    }
    return status;
}
extern "C" int evaluate_country(const double *policies,int64_t profiles,int n,int paths,int years,int workers,
 const double *c,const double *country,const double *supply,const double *growth,const double *gridcap,
 const double *weights,const double *targets,const int32_t *initial,const double *tape,const double *projects,
 int states,int nprojects,const int8_t *choices,const int32_t *transitions,const double *cdf,
 const int32_t *game_initial,int analytic,int pathwise,double *output) {
    Tables tables{states,nprojects,choices,transitions,cdf,game_initial};
    return evaluate_impl(policies,profiles,n,paths,years,workers,c,country,supply,growth,gridcap,
        weights,targets,initial,tape,projects,tables,analytic,pathwise,output);
}
extern "C" int evaluate_dynamic_country(const double *policies,int64_t profiles,int n,int paths,int years,int workers,
 const double *c,const double *country,const double *supply,const double *growth,const double *gridcap,
 const double *weights,const double *targets,const int32_t *initial,const double *tape,const double *projects,
 int states,int nprojects,const int8_t *choices,const int32_t *transitions,const double *cdf,
 const int32_t *game_initial,const double *rule_fees,const int32_t *rule_changed,
 int analytic,int pathwise,double *output) {
    Tables tables{states,nprojects,choices,transitions,cdf,game_initial,2,rule_fees,rule_changed};
    return evaluate_impl(policies,profiles,n,paths,years,workers,c,country,supply,growth,gridcap,
        weights,targets,initial,tape,projects,tables,analytic,pathwise,output);
}
extern "C" int country_openmp() {
#ifdef _OPENMP
    return 1;
#else
    return 0;
#endif
}
