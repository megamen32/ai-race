// Bounded exact market/context regression against the preserved frozen source.
#include <cstring>
#include <iomanip>
#include <iostream>
#include <random>
#include <stdexcept>
#include <string>
#include <vector>
#include "candidate_source.inc"
#include "baseline_market.inc"

namespace {
struct Fixture {
    std::vector<double> w,a,cap,ec;
    double supply=1,floor=.05;
    std::string kind;
    int n() const { return static_cast<int>(w.size()); }
};
uint64_t bitPattern(double x) { uint64_t b;std::memcpy(&b,&x,sizeof b);return b; }
double original(const Fixture& f,int analytic=0) {
    return frozen_market::market(f.n(),f.w.data(),f.a.data(),f.cap.data(),f.ec.data(),f.supply,f.floor,analytic);
}
double candidate(const Fixture& f,int analytic=1) {
    return market(f.n(),f.w.data(),f.a.data(),f.cap.data(),f.ec.data(),f.supply,f.floor,analytic);
}
double originalDemand(const Fixture& f,double p) {
    return frozen_market::demand(p,f.w.data(),f.a.data(),f.cap.data(),f.ec.data(),f.n());
}
double uniform(std::mt19937_64& rng) { return static_cast<double>(rng()>>11)*(1.0/9007199254740992.0); }
double logUniform(std::mt19937_64& rng,double lo,double hi) { return std::pow(10.,lo+(hi-lo)*uniform(rng)); }
Fixture generated(std::mt19937_64& rng,int n,int regime) {
    Fixture f;f.w.resize(n);f.a.resize(n);f.cap.resize(n);f.ec.resize(n);
    const bool wide=regime==3;
    const double priceScale=wide?logUniform(rng,-80,80):1.;
    const double cashScale=wide?logUniform(rng,-80,80):1.;
    f.floor=priceScale*(wide?logUniform(rng,-4,0):.05);
    const double e=priceScale*(wide?logUniform(rng,-4,4):.35);
    for(int j=0;j<n;++j) {
        f.w[j]=cashScale*logUniform(rng,wide?-6:-2,wide?6:1.3);
        f.a[j]=f.w[j]*(.05+2*uniform(rng));
        f.cap[j]=f.w[j]/f.floor*(.02+.8*uniform(rng));
        f.ec[j]=e*(regime==2?(0.5+uniform(rng)):1.);
        if(regime==4) {
            if(j%7==0)f.w[j]=0;
            if(j%11==0)f.a[j]=0;
            if(j%13==0)f.cap[j]=0;
        }
    }
    const double atFloor=originalDemand(f,f.floor);
    if(atFloor>0&&std::isfinite(atFloor))
        f.supply=atFloor*(regime==1?1.05+uniform(rng):.03+.94*uniform(rng));
    else f.supply=1.;
    f.kind=regime==1?"floor-clearing":regime==2?"heterogeneous":wide?"wide-range":regime==4?"zero-actors":"equal-constrained";
    return f;
}
Fixture boundary(std::mt19937_64& rng,int index) {
    Fixture f;f.floor=logUniform(rng,-6,3);f.supply=logUniform(rng,-4,4);
    const double e=logUniform(rng,-6,3), high=f.floor*(1.01+100*uniform(rng));
    double lo=f.floor,hi=high;
    const int steps=1+(index%36);
    for(int k=0;k<steps;++k) {
        const double mid=(lo+hi)*.5;
        if(rng()&1)lo=mid;else hi=mid;
    }
    const double target=(lo+hi)*.5;
    f.w={high*f.supply};f.a={(target+e)*f.supply};
    if(index%3==0)f.a[0]=std::nextafter(f.a[0],0.);
    if(index%3==1)f.a[0]=std::nextafter(f.a[0],std::numeric_limits<double>::infinity());
    f.cap={f.w[0]/f.floor*2};f.ec={e};f.kind="rounded-midpoint-boundary";
    return f;
}
std::vector<Fixture> specialFixtures() {
    std::vector<Fixture> out;
    auto add=[&](std::string kind,std::vector<double>w,std::vector<double>a,std::vector<double>cap,std::vector<double>ec,double supply,double floor) {
        Fixture f;f.kind=kind;f.w=w;f.a=a;f.cap=cap;f.ec=ec;f.supply=supply;f.floor=floor;out.push_back(f);
    };
    add("analytic-energy",{100},{80},{10000},{.3},5,.02);
    add("analytic-cash",{100},{200},{10000},{.3},5,.02);
    add("supply-equality",{100},{100},{2},{.3},2,.02);
    add("zero-ec-fallback",{100},{80},{10000},{0},5,.02);
    add("mixed-active-sets",{1,100,200},{2,3,100},{10,.1,100},{.3,.3,.3},3,.02);
    add("all-zero",{0,0},{0,0},{0,0},{.3,.3},1,.02);
    add("floor-high-identical",{.01},{.01},{1},{.3},1,.02);
    add("overflow-root",{1e200},{8e199},{1e200},{1e100},1e100,1);
    add("underflow-root",{1e-200},{8e-201},{1e-100},{1e-100},1e-100,1e-110);
    for(double floor:{.01,.1,1.,1e10}) {
        const double high=std::nextafter(floor,std::numeric_limits<double>::infinity());
        add("one-ulp-bracket",{high},{2*high},{100},{floor},1,floor);
        add("exact-demand-midpoint",{4*floor},{3*floor},{100},{floor},1,floor);
    }
    // Domain failures must reach the original fallback without a certificate.
    add("negative-cap-fallback",{100,100},{80,80},{-1,10000},{.3,.3},5,.02);
    add("nonfinite-cap-fallback",{100},{80},{std::numeric_limits<double>::infinity()},{.3},5,.02);
    add("nan-cap-fallback",{100},{80},{std::numeric_limits<double>::quiet_NaN()},{.3},5,.02);
    return out;
}
void checkOne(const Fixture& f,uint64_t ordinal) {
    const double reference=original(f),disabled=candidate(f,0),enabled=candidate(f,1);
    if(bitPattern(reference)!=bitPattern(disabled)||bitPattern(reference)!=bitPattern(enabled)) {
        std::cerr<<"mismatch at "<<ordinal<<" kind="<<f.kind<<" n="<<f.n()<<" reference="<<std::hexfloat<<reference<<" disabled="<<disabled<<" enabled="<<enabled<<"\n";
        std::cerr<<"supply="<<f.supply<<" floor="<<f.floor<<"\n";
        for(int j=0;j<f.n();++j)std::cerr<<j<<" "<<f.w[j]<<" "<<f.a[j]<<" "<<f.cap[j]<<" "<<f.ec[j]<<"\n";
        throw std::runtime_error("market endpoint changed bitwise");
    }
}
#if F_MARKET_ANALYTIC != 1
#error Regression must exercise the enabled market adapter
#endif
#if F_EXACT_CONTINUATION_MEMO != 1
#error Regression must exercise the enabled continuation memo
#endif
#ifndef F_MARKET_INSTRUMENT
#error Regression requires test-only branch counters
#endif
uint64_t checkContext() {
    uint64_t checked=0;
    for(int n:{1,3,232}) {
        World original{},changed{};
        std::vector<double> alignment(n),other(n);
        for(int j=0;j<n;++j) {
            original.previous[j]=j%3;
            alignment[j]=other[j]=j==0?0.:.4;
            for(int k=0;k<7;++k)original.x[j][k]=1.+j*7+k;
        }
        auto expect=[&](bool equal,const World& a,const double* aa,const World& b,const double* ba) {
            ++checked;
            if(continuation_context_equal(a,aa,b,ba,n)!=equal)
                throw std::runtime_error("continuation context key equivalence changed");
        };
        changed=original;changed.previous[0]=2;
        expect(true,original,alignment.data(),changed,other.data());
        changed.previous[0]=1;
        expect(false,original,alignment.data(),changed,other.data());
        for(int j=0;j<n;++j)for(int k=0;k<7;++k) {
            changed=original;changed.x[j][k]=std::nextafter(changed.x[j][k],INFINITY);
            expect(false,original,alignment.data(),changed,alignment.data());
        }
        for(int j=0;j<n;++j) {
            other=alignment;other[j]=std::nextafter(other[j],INFINITY);
            expect(false,original,alignment.data(),original,other.data());
        }
        other=alignment;other[0]=-0.;
        expect(false,original,alignment.data(),original,other.data());
        original.x[0][0]=0.;changed=original;changed.x[0][0]=-0.;
        expect(false,original,alignment.data(),changed,alignment.data());
    }
    return checked;
}
void verify(uint64_t count) {
    const auto adapter=make_model(1,1,.97,nullptr,nullptr,nullptr,nullptr,nullptr,nullptr);
    if(adapter.analytic!=1)throw std::runtime_error("physical adapter bypasses enabled market");
    std::mt19937_64 rng(0x514d41524b455437ULL);
    uint64_t checked=0;
    market_counters={};
    for(const auto& f:specialFixtures())checkOne(f,checked++);
    const int sizes[]={1,3,6,16,64,227,232,256};
    for(uint64_t k=0;k<count;++k) {
        Fixture f=k%4==0?boundary(rng,static_cast<int>(k)):generated(rng,sizes[(k/5)%8],static_cast<int>(k%5));
        checkOne(f,checked++);
    }
    if(!market_counters.certificate_hits||!market_counters.analytic_fallbacks||!market_counters.floor_clears)
        throw std::runtime_error("market regression omitted certificate, fallback, or floor path");
    const auto contexts=checkContext();
    std::cout<<"{\"schema\":\"recursive-f-exact-cpp-regression/1\",\"status\":\"passed\",\"market_fixtures\":"<<checked
             <<",\"random_seed\":\"0x514d41524b455437\",\"bitwise_mismatches\":0,\"context_key_checks\":"<<contexts
             <<",\"adapter_market_enabled\":true,\"continuation_memo_enabled\":true,\"certificate_hits\":"<<market_counters.certificate_hits
             <<",\"analytic_fallbacks\":"<<market_counters.analytic_fallbacks<<",\"floor_clears\":"<<market_counters.floor_clears<<"}\n";
}
} // namespace
int main(int argc,char** argv) {
    try {verify(argc>1?std::stoull(argv[1]):1000);return 0;}
    catch(const std::exception& e){std::cerr<<e.what()<<"\n";return 1;}
}
