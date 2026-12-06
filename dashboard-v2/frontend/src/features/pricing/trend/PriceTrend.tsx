import {
  useEffect,
  useMemo,
  useState
} from "react";

import {
  useQuery
} from "@tanstack/react-query";

import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Legend,
  ReferenceLine
} from "recharts";

import {
  api
} from "../../../lib/api";
import type { TrendResponse, TrendRow } from "../../../types/pricing";
import { buildPriceIndex, productKey } from "./priceIndex";



export function PriceTrend({ initialData }: { initialData?: TrendResponse }) {

const [country,setCountry] = useState("pk");
const [brand,setBrand] = useState("samsung");
const [sku,setSku] = useState("");
const [memory,setMemory] = useState("");


const getDefaultDateRange = () => {

  const today = new Date();

  const end =
    today.toISOString().slice(0,10);


  const startDate =
    new Date();

  startDate.setDate(
    today.getDate()-6
  );


  const start =
    startDate.toISOString().slice(0,10);


  return {
    start,
    end
  };

};


const defaultDateRange =
  getDefaultDateRange();


const [dateFrom,setDateFrom] =
  useState(defaultDateRange.start);


const [dateTo,setDateTo] =
  useState(defaultDateRange.end);

  const [
    selectedPlatforms,
    setSelectedPlatforms
  ] = useState<string[]>([]);


  const trend = useQuery({
    queryKey:[
      "price-trend"
    ],
    queryFn:()=>api.trend(new URLSearchParams()),
    initialData
  });


  const rows = trend.data?.rows ?? [];


  /*
   * Platform Configuration
   */

  const platformStyle:any = {


    daraz:{
      label:"Daraz",
      color:"#ef7d3c",
      dash:"0"
    },


    priceoye:{
      label:"Priceoye",
      color:"#3fa46a",
      dash:"6 4"
    },


    pickaboo:{
      label:"Pickaboo",
      color:"#2b7bd9",
      dash:"3 3"
    }


  };





  /*
   * Country Options
   */


  const countries = useMemo(()=>{


    return [
      ...new Set(
        rows
        .map((r:any)=>r.country)
        .filter(Boolean)
      )
    ];


  },[rows]);





  /*
   * Brand Options
   * Country dependent
   */


  const brandRows = useMemo(()=>{


    return rows.filter((r:any)=>{


      if(
        country &&
        r.country!==country
      ){
        return false;
      }


      return true;


    });


  },[
    rows,
    country
  ]);





  const brands = useMemo(()=>{


    return [
      ...new Set(
        brandRows
        .map((r:any)=>r.brand)
        .filter(Boolean)
      )
    ];


  },[
    brandRows
  ]);





  /*
   * SKU Options
   * Country + Brand dependent
   */


  const skuRows = useMemo(()=>{


    return rows.filter((r:any)=>{


      if(
        country &&
        r.country!==country
      ){
        return false;
      }


      if(
        brand &&
        r.brand!==brand
      ){
        return false;
      }


      return true;


    });


  },[
    rows,
    country,
    brand
  ]);





  const skus = useMemo(()=>{


    return [
      ...new Set(
        skuRows
        .map((r:any)=>r.sku)
        .filter(Boolean)
      )
    ];


  },[
    skuRows
  ]);





  /*
   * Memory Options
   * Country + Brand + SKU dependent
   */


  const memoryRows = useMemo(()=>{


    return rows.filter((r:any)=>{


      if(
        country &&
        r.country!==country
      ){
        return false;
      }


      if(
        brand &&
        r.brand!==brand
      ){
        return false;
      }


      if(
        sku &&
        r.sku!==sku
      ){
        return false;
      }


      return true;


    });


  },[
    rows,
    country,
    brand,
    sku
  ]);





  const memories = useMemo(()=>{


    return [
      ...new Set(
        memoryRows
        .map((r:any)=>r.memory)
        .filter(Boolean)
      )
    ];


  },[
    memoryRows
  ]);





  /*
   * Reset dependent dropdown
   */


  useEffect(()=>{

    setBrand("");
    setSku("");
    setMemory("");

  },[
    country
  ]);





  useEffect(()=>{

    setSku("");
    setMemory("");

  },[
    brand
  ]);





  useEffect(()=>{

    setMemory("");

  },[
    sku
  ]);




  /*
   * Init Date Range
   */



  /*
   * Main Filter Data
   */


  const filteredRows = useMemo(()=>{


    return rows.filter((r:any)=>{


      if(
        country &&
        r.country!==country
      ){

        return false;

      }



      if(
        brand &&
        r.brand!==brand
      ){

        return false;

      }



      if(
        sku &&
        r.sku!==sku
      ){

        return false;

      }




      if(
        memory &&
        r.memory!==memory
      ){

        return false;

      }





      if(
        dateFrom &&
        r.date < dateFrom
      ){

        return false;

      }





      if(
        dateTo &&
        r.date > dateTo
      ){

        return false;

      }



      return true;


    });


  },[
    rows,
    country,
    brand,
    sku,
    memory,
    dateFrom,
    dateTo
  ]);







  /*
   * Available Platforms
   */


  const availablePlatforms = useMemo(()=>{


    return [
      ...new Set(

        filteredRows
        .map((r:any)=>r.platform)
        .filter(Boolean)

      )
    ];


  },[
    filteredRows
  ]);







  /*
   * Sync Platform Selection
   */


  useEffect(()=>{


    setSelectedPlatforms(
      availablePlatforms
    );


  },[
    availablePlatforms.join(",")
  ]);







  const togglePlatform=(platform:string)=>{


    setSelectedPlatforms(prev=>{


      if(
        prev.includes(platform)
      ){

        return prev.filter(
          x=>x!==platform
        );

      }



      return [
        ...prev,
        platform
      ];


    });


  };







  /*
   * Chart Data
   */


  // Several products in view: plotting one raw price per platform and day
  // would show whichever product came last. Show the comparable price
  // index instead; raw prices only when exactly one product is selected.
  const productCount = useMemo(
    ()=>new Set(filteredRows.map((row:TrendRow)=>productKey(row))).size,
    [filteredRows]
  );
  const indexMode = productCount > 1;

  const competitorPlatforms = useMemo(
    ()=>availablePlatforms.filter((p:any)=>p!=="daraz"),
    [availablePlatforms]
  );

  const chartData = useMemo(()=>{

    if(indexMode){
      return buildPriceIndex(
        filteredRows,
        competitorPlatforms.filter((p:any)=>selectedPlatforms.includes(p))
      );
    }

    const result:any={};

    filteredRows.forEach((row:any)=>{
      if(!selectedPlatforms.includes(row.platform)){
        return;
      }
      if(!result[row.date]){
        result[row.date]={ date:row.date };
      }
      result[row.date][row.platform]=row.price;
    });

    return Object.values(result)
      .sort((a:any,b:any)=>a.date.localeCompare(b.date));

  },[
    filteredRows,
    selectedPlatforms,
    indexMode,
    competitorPlatforms
  ]);

  const currency = country === "bd" ? "BDT" : country === "np" ? "NPR" : "PKR";

  const linePlatforms = indexMode ? competitorPlatforms : availablePlatforms;

  if(trend.isLoading){


    return (

      <div
      className="
      rounded-xl
      border
      bg-white
      p-6
      "
      >

        Loading...

      </div>

    );


  }

  if(trend.isError && !trend.data){
    return (
      <div className="rounded-xl border bg-white p-6 text-center">
        <h3 className="font-bold text-red-700">Price trend unavailable</h3>
        <p className="mt-2 text-sm text-slate-500">
          The request timed out or the pricing service could not respond.
        </p>
        <button
          className="mt-4 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white"
          onClick={() => trend.refetch()}
        >
          Retry
        </button>
      </div>
    );
  }





  return (

<section
className="
rounded-xl
border
bg-white
p-6
"
>

{trend.isError && (
  <div className="mb-4 flex items-center justify-between rounded-lg bg-amber-50 px-4 py-3 text-sm text-amber-800">
    <span>Could not refresh price trends. Showing the last successful result.</span>
    <button className="font-semibold underline" onClick={() => trend.refetch()}>Retry</button>
  </div>
)}


<h3
className="
mb-4
font-bold
text-lg
"
>
Price Trend Chart
</h3>








<div
className="
grid
grid-cols-6
gap-4
mb-6
"
>






<div>

<label className="text-sm text-slate-500">
Country
</label>


<select

className="
mt-1
w-full
rounded-lg
border
p-2
"

value={country}

onChange={(e)=>
setCountry(
e.target.value
)
}

>


<option value="">
All
</option>


{
countries.map((x:any)=>(

<option
key={x}
value={x}
>

{x.toUpperCase()}

</option>

))
}


</select>


</div>








<div>

<label className="text-sm text-slate-500">
Brand
</label>


<select

className="
mt-1
w-full
rounded-lg
border
p-2
"

value={brand}

onChange={(e)=>
setBrand(
e.target.value
)
}

>


<option value="">
All
</option>


{
brands.map((x:any)=>(

<option
key={x}
value={x}
>

{x}

</option>

))
}


</select>


</div>








<div>

<label className="text-sm text-slate-500">
SKU
</label>


<select

className="
mt-1
w-full
rounded-lg
border
p-2
"

value={sku}

onChange={(e)=>
setSku(
e.target.value
)
}

>


<option value="">
All
</option>


{
skus.map((x:any)=>(

<option
key={x}
value={x}
>

{x}

</option>

))
}


</select>


</div>








<div>

<label className="text-sm text-slate-500">
Memory
</label>


<select

className="
mt-1
w-full
rounded-lg
border
p-2
"

value={memory}

onChange={(e)=>
setMemory(
e.target.value
)
}

>


<option value="">
All
</option>


{
memories.map((x:any)=>(

<option
key={x}
value={x}
>

{x}

</option>

))
}


</select>


</div>








<div
className="
col-span-2
"
>

<label className="text-sm text-slate-500">
Date Range
</label>



<div
className="
flex
gap-2
"
>


<input

type="date"
lang="en"

className="
mt-1
w-full
min-w-0
rounded-lg
border
p-2
"

value={dateFrom}

onChange={(e)=>
setDateFrom(
e.target.value
)
}

/>



<input

type="date"
lang="en"

className="
mt-1
w-full
min-w-0
rounded-lg
border
p-2
"

value={dateTo}

onChange={(e)=>
setDateTo(
e.target.value
)
}

/>


</div>


</div>







</div>








{/* Platform Filter */}


<div
className="
flex
gap-3
flex-wrap
mb-6
"
>


{
availablePlatforms.map((p:any)=>{


const active =
selectedPlatforms.includes(p);


const style =
platformStyle[p] || {

label:p,

color:"#6e6e73"

};



return (


<button

key={p}

onClick={()=>
togglePlatform(p)
}

className="
px-5
py-2
rounded-lg
border
text-sm
font-medium
transition-all
"

style={{

backgroundColor:
active
?
style.color
:
"white",


borderColor:
style.color,


color:
active
?
"white"
:
style.color

}}

>


{
active
?
"✓ "
:
""
}


{style.label}


</button>


)


})

}


</div>








{indexMode && (
<p className="mb-3 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">
{productCount} products in view, so the chart shows the Daraz price index: the average of Daraz ÷ competitor price
across products that are in stock and priced on both sides that day (after vouchers; gaps above 15% left out as likely mismatches). 100 = same price;
104 = Daraz 4% dearer. Pick one SKU and memory to see actual prices.
</p>
)}

<div

className="
h-[400px]
w-full
"

>


<ResponsiveContainer
width="100%"
height="100%"
>


<LineChart
data={chartData}
>


<CartesianGrid
strokeDasharray="3 3"
/>





<XAxis

dataKey="date"

tickFormatter={(v)=>{


const d =
new Date(v);


return `${d.toLocaleString(
"en-US",
{
month:"short"
}
)} ${d.getDate()}`;


}}

/>







<YAxis
domain={indexMode
? [(min:number)=>Math.floor(Math.min(min, 98)), (max:number)=>Math.ceil(Math.max(max, 102))]
: [0,"auto"]}
tickFormatter={(value)=>{
if(indexMode){
return `${value}`;
}
if(value>=1000){
return `${Math.round(value/1000)}K`;
}
return value;
}}
/>

<Tooltip
formatter={(value:any,name:any,item:any)=>indexMode
? [
`${Number(value).toFixed(1)} (${item?.payload?.[`${item?.dataKey}__n`] ?? 0} SKUs)`,
name
]
: [
`${currency} ${Number(value).toLocaleString()}`,
name
]}
/>

<Legend
verticalAlign="top"
align="right"
/>

{indexMode && (
<ReferenceLine
y={100}
stroke="#aeaeb2"
strokeDasharray="4 4"
label={{ value:"Parity", position:"insideTopLeft", fill:"#6e6e73", fontSize:11 }}
/>
)}

{
linePlatforms.map((p:any)=>{
const style =
platformStyle[p] || {
label:p,
color:"#6e6e73",
dash:"0"
};
return (
<Line
key={p}
type="monotone"
dataKey={p}
name={indexMode ? `Daraz vs ${style.label}` : style.label}
connectNulls
stroke={style.color}
strokeWidth={2}
strokeDasharray={style.dash}
dot={{ r:4, strokeWidth:2 }}
activeDot={{ r:6 }}
/>

)


})

}





</LineChart>


</ResponsiveContainer>


</div>







</section>


  );


}
